from __future__ import annotations

import json
import uuid
from typing import Callable

from clu.agents.base_agent import BaseAgent


class SubagentTool:
    """Delegate a bounded task to an isolated child agent.

    The child gets a fresh conversation context and only the tools explicitly
    supplied by the factory. Its transcript is never merged into the parent;
    only a bounded result is returned.
    """

    name = "subagent"

    def __init__(
        self,
        agent_factory: Callable[[], BaseAgent],
        *,
        max_children: int | None = None,
        max_task_chars: int = 8_000,
        max_result_chars: int = 12_000,
        max_total_cost_usd: float | None = None,
        max_child_cost_usd: float | None = None,
        max_followup_rounds: int = 2,
        max_followup_steps: int = 3,
    ):
        self.agent_factory = agent_factory
        self.max_children = max_children
        self.max_task_chars = max_task_chars
        self.max_result_chars = max_result_chars
        self.max_total_cost_usd = max_total_cost_usd
        self.max_child_cost_usd = max_child_cost_usd
        if not isinstance(max_followup_rounds, int) or isinstance(max_followup_rounds, bool) or max_followup_rounds < 0:
            raise ValueError("max_followup_rounds must be a non-negative integer")
        if not isinstance(max_followup_steps, int) or isinstance(max_followup_steps, bool) or max_followup_steps < 1:
            raise ValueError("max_followup_steps must be a positive integer")
        self.max_followup_rounds = max_followup_rounds
        self.max_followup_steps = max_followup_steps
        self._sessions: dict[str, dict] = {}
        self.total_cost_usd = 0.0
        self.calls = 0
        self.results: list[dict] = []

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": (
                "Delegate a bounded task to a child with isolated context. To challenge or verify its report, "
                "call again with its session_id and a specific follow-up question; it retains context. "
                f"Each child allows at most {self.max_followup_rounds} follow-up rounds, each bounded to "
                f"{self.max_followup_steps} agent steps. Review evidence independently; child claims are leads, not proof."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "Initial bounded task, or a focused verification/challenge question when session_id is supplied."},
                    "session_id": {"type": "string", "description": "Omit to create a child; supply the returned ID to continue that same child."},
                },
                "required": ["task"],
                "additionalProperties": False,
            },
        }

    def call(self, args: dict) -> dict:
        task = args.get("task")
        if not isinstance(task, str) or not task.strip():
            return {"status": "error", "error": "task must be a non-empty string"}
        if len(task) > self.max_task_chars:
            return {"status": "error", "error": f"task exceeds {self.max_task_chars} characters"}
        session_id = args.get("session_id")
        if session_id is not None:
            if not isinstance(session_id, str) or session_id not in self._sessions:
                return {"status": "error", "error": "unknown session_id"}
            return self._follow_up(session_id, task.strip())
        if self.max_children is not None and self.calls >= self.max_children:
            return {"status": "limit_reached", "max_children": self.max_children}
        if self.max_total_cost_usd is not None and self.total_cost_usd >= self.max_total_cost_usd:
            return {"status": "budget_exhausted", "spent_usd": self.total_cost_usd}

        child = self.agent_factory()
        if self.max_child_cost_usd is not None:
            remaining = (self.max_total_cost_usd - self.total_cost_usd
                         if self.max_total_cost_usd is not None else self.max_child_cost_usd)
            child.max_cost_usd = min(self.max_child_cost_usd, remaining)
        self.calls += 1
        try:
            result = child.run(task.strip())
        except Exception as error:
            payload = {"status": "error", "error": f"{type(error).__name__}: {error}"}
            self._record_cost(child, payload)
            self.results.append(payload)
            return payload
        session_id = uuid.uuid4().hex
        self._sessions[session_id] = {
            "agent": child,
            "followups": 0,
            "reported_cost": 0.0,
            "budget": self._optional_cost(getattr(child, "max_cost_usd", None)),
        }
        return self._make_payload(session_id, child, result, session=self._sessions[session_id])

    def _follow_up(self, session_id: str, task: str) -> dict:
        session = self._sessions[session_id]
        if session["followups"] >= self.max_followup_rounds:
            return {
                "status": "followup_limit_reached",
                "session_id": session_id,
                "max_followup_rounds": self.max_followup_rounds,
            }
        if self.max_total_cost_usd is not None and self.total_cost_usd >= self.max_total_cost_usd:
            return {"status": "budget_exhausted", "session_id": session_id, "spent_usd": self.total_cost_usd}
        child = session["agent"]
        if session["budget"] is not None:
            # Child cost is cumulative; translate remaining incremental budget into
            # an absolute child ceiling without refunding unused allowance elsewhere.
            remaining_total = (self.max_total_cost_usd - self.total_cost_usd
                               if self.max_total_cost_usd is not None else session["budget"] - self._child_cost(child))
            child.max_cost_usd = min(session["budget"], self._child_cost(child) + max(0.0, remaining_total))
        session["followups"] += 1
        try:
            result = child.continue_run(task, max_steps=self.max_followup_steps)
        except Exception as error:
            payload = {"status": "error", "error": f"{type(error).__name__}: {error}", "session_id": session_id}
            self._record_cost(child, payload, session)
            self.results.append(payload)
            return payload
        return self._make_payload(session_id, child, result, session=session)

    def _make_payload(self, session_id: str, child: BaseAgent, result, *, session: dict | None = None) -> dict:
        cost = self._child_cost(child)
        if not isinstance(result, dict):
            result = {"content": str(result)}
        previous = session["reported_cost"] if session else 0.0
        payload = {
            "status": "completed" if result.get("role") != "exit" else "incomplete",
            "session_id": session_id,
            "result": result,
            "cost_usd": max(0.0, cost - previous),
            "total_cost_usd": cost,
            "loops": getattr(child, "loop_count", None),
            "followups_remaining": self.max_followup_rounds - (session["followups"] if session else 0),
        }
        self._record_cost(child, payload, session)
        rendered = json.dumps(payload, ensure_ascii=False, default=str)
        if len(rendered) > self.max_result_chars:
            payload = {
                "status": "truncated",
                "session_id": session_id,
                "result": rendered[: self.max_result_chars] + "...[truncated]",
                "cost_usd": payload["cost_usd"],
                "total_cost_usd": cost,
                "loops": payload["loops"],
                "followups_remaining": payload["followups_remaining"],
            }
        self.results.append(payload)
        return payload

    @staticmethod
    def _optional_cost(value) -> float | None:
        try:
            return None if value is None else max(0.0, float(value))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _child_cost(child: BaseAgent) -> float:
        try:
            return max(0.0, float(getattr(child, "cost_usd", 0.0) or 0.0))
        except (TypeError, ValueError):
            return 0.0

    def _record_cost(self, child: BaseAgent, payload: dict, session: dict | None = None) -> None:
        current = self._child_cost(child)
        previous = session["reported_cost"] if session else 0.0
        payload["cost_usd"] = max(0.0, current - previous)
        if session is not None:
            session["reported_cost"] = current
        self.total_cost_usd += payload["cost_usd"]
