from __future__ import annotations

import json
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
        max_total_cost_usd: float = 0.0,
        max_child_cost_usd: float = 0.0,
    ):
        self.agent_factory = agent_factory
        self.max_children = max_children
        self.max_task_chars = max_task_chars
        self.max_result_chars = max_result_chars
        self.max_total_cost_usd = max_total_cost_usd
        self.max_child_cost_usd = max_child_cost_usd
        self.total_cost_usd = 0.0
        self.calls = 0
        self.results: list[dict] = []

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": (
                "Delegate a bounded coding, research, analysis, or review task to a sub-agent. "
                "It has a separate context and returns a concise handoff. Child capabilities "
                "are controlled by the host. You remain responsible for reviewing its work, "
                "checking evidence, running validation, and meeting quality/performance goals."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "A bounded task with scope, constraints, acceptance criteria, and expected handoff/evidence."},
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
        if self.max_children is not None and self.calls >= self.max_children:
            return {"status": "limit_reached", "max_children": self.max_children}

        if self.max_total_cost_usd and self.total_cost_usd >= self.max_total_cost_usd:
            return {"status": "budget_exhausted", "spent_usd": self.total_cost_usd}
        child = self.agent_factory()
        if self.max_child_cost_usd > 0:
            remaining = self.max_total_cost_usd - self.total_cost_usd if self.max_total_cost_usd > 0 else self.max_child_cost_usd
            child.max_cost_usd = min(self.max_child_cost_usd, remaining)
        self.calls += 1
        try:
            result = child.run(task.strip())
            if not isinstance(result, dict):
                result = {"content": str(result)}
            payload = {
                "status": "completed" if result.get("role") != "exit" else "incomplete",
                "result": result,
                "cost_usd": getattr(child, "cost_usd", 0.0),
                "loops": getattr(child, "loop_count", None),
            }
        except Exception as error:
            payload = {"status": "error", "error": f"{type(error).__name__}: {error}"}
        self.total_cost_usd += float(payload.get("cost_usd", 0.0) or 0.0)
        rendered = json.dumps(payload, ensure_ascii=False, default=str)
        if len(rendered) > self.max_result_chars:
            rendered = rendered[: self.max_result_chars] + "...[truncated]"
            payload = {
                "status": "truncated",
                "result": rendered,
                "cost_usd": payload.get("cost_usd", 0.0),
                "loops": payload.get("loops"),
            }
        self.results.append(payload)
        return payload
