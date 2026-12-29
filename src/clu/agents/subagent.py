from __future__ import annotations

import json
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable

from clu.agents.base_agent import BaseAgent
from clu.agents.mailbox import MailboxBackend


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
        mailbox: MailboxBackend | None = None,
        mailbox_id: str | None = None,
        parent_agent_id: str | None = None,
        parent_mailbox_tool=None,
        async_execution: bool = False,
        max_concurrent_children: int = 4,
        adversarial_pairs: bool = False,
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
        self.mailbox = mailbox
        self.mailbox_id = mailbox_id
        self.parent_agent_id = parent_agent_id
        self.parent_mailbox_tool = parent_mailbox_tool
        self._parent_cursor = getattr(parent_mailbox_tool, "last_received_id", 0)
        self.async_execution = async_execution
        self.adversarial_pairs = bool(adversarial_pairs)
        # Discourage tight poll loops when pairs are debating asynchronously.
        self.min_poll_interval_sec = 2.0 if self.adversarial_pairs else 0.0
        if not isinstance(max_concurrent_children, int) or isinstance(max_concurrent_children, bool) or max_concurrent_children < 1:
            raise ValueError("max_concurrent_children must be a positive integer")
        self._executor = (
            ThreadPoolExecutor(
                max_workers=max_concurrent_children,
                thread_name_prefix="clu-subagent",
            )
            if async_execution
            else None
        )
        self._sessions: dict[str, dict] = {}
        self._pairs: list[dict] = []
        self.total_cost_usd = 0.0
        self.calls = 0
        self.results: list[dict] = []

    @property
    def schema(self) -> dict:
        actions = ["start", "message", "poll", "continue"]
        description = (
            "Delegate a bounded task to a child with isolated context. "
            "Start a worker, keep doing other work, and poll its session; send it a message "
            "while it runs or continue it for a bounded follow-up turn after it completes. "
        )
        action_help = (
            "Start a worker; queue a message; check a running worker; or continue a completed worker."
        )
        if self.adversarial_pairs:
            actions = ["start", "start_pair", "message", "poll", "continue"]
            description += (
                "Use action='start_pair' to launch a challenger+skeptic pair that must debate "
                "via mailbox before CONSENSUS:/UNRESOLVED:. "
            )
            action_help = (
                "Start a worker; start an adversarial challenger+skeptic pair; "
                "queue a message; check a running worker; or continue a completed worker."
            )
        description += (
            "Check returned messages and reply_to IDs to continue discussions. "
            f"Each child allows at most {self.max_followup_rounds} follow-up rounds, each bounded to "
            f"{self.max_followup_steps} agent steps. Review evidence independently; child claims are leads, not proof."
        )
        return {
            "type": "function",
            "name": self.name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": actions,
                        "description": action_help,
                    },
                    "task": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "description": "Initial task, message, or bounded follow-up prompt; null for poll.",
                    },
                    "session_id": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "description": "Omit for start/start_pair; use the returned ID to message, poll, or continue that worker.",
                    },
                    "reply_to": {
                        "anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}],
                        "description": "Optional worker message ID being answered when action is message.",
                    },
                },
                "required": ["action", "task", "session_id", "reply_to"],
                "additionalProperties": False,
            },
        }

    def call(self, args: dict) -> dict:
        task = args.get("task")
        session_id = args.get("session_id")
        action = args.get("action")
        # Preserve the original call shape for existing callers and local tools.
        if action is None:
            action = "continue" if session_id is not None else "start"
        if action not in {"start", "start_pair", "message", "poll", "continue"}:
            return {"status": "error", "error": "action must be start, start_pair, message, poll, or continue"}
        if action == "poll":
            if not isinstance(session_id, str) or session_id not in self._sessions:
                return {"status": "error", "error": "unknown session_id"}
            return self._poll(session_id)
        if action in {"start", "start_pair"} and session_id is not None:
            return {"status": "error", "error": "omit session_id when starting a worker"}
        if action in {"message", "continue"}:
            if not isinstance(session_id, str) or session_id not in self._sessions:
                return {"status": "error", "error": "unknown session_id"}
        if not isinstance(task, str) or not task.strip():
            return {"status": "error", "error": "task must be a non-empty string"}
        if len(task) > self.max_task_chars:
            return {"status": "error", "error": f"task exceeds {self.max_task_chars} characters"}
        if action == "message":
            return self._send_to_worker(session_id, task.strip(), args.get("reply_to"))
        if action == "continue":
            return self._follow_up(session_id, task.strip())
        if action == "start_pair":
            return self._start_pair(task.strip())
        return self._start_worker(task.strip(), role=None)

    def _start_pair(self, task: str) -> dict:
        if not self.adversarial_pairs:
            return {
                "status": "error",
                "error": "start_pair requires adversarial pairs (pass --adversarial-pairs)",
            }
        if self.mailbox is None or self.mailbox_id is None:
            return {"status": "error", "error": "start_pair requires a shared mailbox"}
        if self.max_children is not None and self.calls + 2 > self.max_children:
            return {"status": "limit_reached", "max_children": self.max_children}
        if self.max_total_cost_usd is not None and self.total_cost_usd >= self.max_total_cost_usd:
            return {"status": "budget_exhausted", "spent_usd": self.total_cost_usd}

        pair_id = uuid.uuid4().hex
        challenger_task = (
            f"[Adversarial pair role: CHALLENGER] [pair_id={pair_id}]\n"
            f"Your counterpart is the SKEPTIC. Discover their agent ID via mailbox "
            f"participants after both start. Debate diagnosis/plan/acceptance checks; "
            f"do not trust them. Prefer investigation over owning final system mutations—"
            f"the parent integrates.\n\n{task}"
        )
        skeptic_task = (
            f"[Adversarial pair role: SKEPTIC] [pair_id={pair_id}]\n"
            f"Your counterpart is the CHALLENGER. Discover their agent ID via mailbox "
            f"participants after both start. Attack their claims with verification checks; "
            f"do not trust them. Prefer read-only inspection; avoid mutating system state.\n\n{task}"
        )
        challenger = self._start_worker(challenger_task, role="challenger")
        if challenger.get("status") == "error" or challenger.get("status") in {"limit_reached", "budget_exhausted"}:
            return challenger
        skeptic = self._start_worker(skeptic_task, role="skeptic")
        if skeptic.get("status") == "error" or skeptic.get("status") in {"limit_reached", "budget_exhausted"}:
            return {
                "status": "error",
                "error": "challenger started but skeptic failed",
                "challenger": challenger,
                "skeptic": skeptic,
            }
        pair = {
            "pair_id": pair_id,
            "challenger_session_id": challenger.get("session_id"),
            "skeptic_session_id": skeptic.get("session_id"),
        }
        self._pairs.append(pair)
        return {
            "status": "pair_started",
            "pair_id": pair_id,
            "challenger": challenger,
            "skeptic": skeptic,
            "protocol": (
                "Workers debate diagnosis/plan/acceptance via mailbox, then publish "
                "CONSENSUS: or UNRESOLVED: (challenger) and CONSENSUS: ACK or UNRESOLVED: "
                "(skeptic). You own mutating integration. Do other work; poll occasionally; "
                "prefer action=message with concrete evidence demands."
            ),
            "messages": self._pending_messages(),
        }

    def _start_worker(self, task: str, *, role: str | None) -> dict:
        if self.max_children is not None and self.calls >= self.max_children:
            return {"status": "limit_reached", "max_children": self.max_children}
        if self.max_total_cost_usd is not None and self.total_cost_usd >= self.max_total_cost_usd:
            return {"status": "budget_exhausted", "spent_usd": self.total_cost_usd}

        session_id = uuid.uuid4().hex
        child = self._spawn_child(session_id, role=role)
        if self.max_child_cost_usd is not None:
            remaining = (self.max_total_cost_usd - self.total_cost_usd
                         if self.max_total_cost_usd is not None else self.max_child_cost_usd)
            child.max_cost_usd = min(self.max_child_cost_usd, remaining)
        self.calls += 1
        self._sessions[session_id] = {
            "agent": child,
            "role": role,
            "followups": 0,
            "reported_cost": 0.0,
            "budget": self._optional_cost(getattr(child, "max_cost_usd", None)),
            "worker_cursor": self._worker_cursor(child),
            "future": None,
            "completion_payload": None,
        }
        session = self._sessions[session_id]
        if self.async_execution:
            assert self._executor is not None
            session["future"] = self._executor.submit(child.run, task)
            payload = self._running_payload(session_id, session)
            if role:
                payload["role"] = role
            return payload
        try:
            result = child.run(task)
        except Exception as error:
            payload = {"status": "error", "error": f"{type(error).__name__}: {error}"}
            if role:
                payload["role"] = role
            self._record_cost(child, payload, session)
            self.results.append(payload)
            return payload
        session["worker_cursor"] = max(session["worker_cursor"], self._worker_cursor(child))
        payload = self._make_payload(
            session_id,
            child,
            result,
            session=session,
            messages=self._pending_messages(),
        )
        if role:
            payload["role"] = role
        return payload

    def _spawn_child(self, session_id: str, *, role: str | None):
        import inspect

        try:
            signature = inspect.signature(self.agent_factory)
            params = signature.parameters
        except (TypeError, ValueError):
            params = {}
        accepts_role = "role" in params
        # Factories used with mailboxes take a worker/session id as the first argument.
        accepts_id = any(name != "role" for name in params)
        if accepts_id and accepts_role:
            return self.agent_factory(session_id, role=role)
        if accepts_id:
            return self.agent_factory(session_id)
        if accepts_role:
            return self.agent_factory(role=role)
        return self.agent_factory()

    def _follow_up(self, session_id: str, task: str) -> dict:
        session = self._sessions[session_id]
        future = session.get("future")
        if future is not None and not future.done():
            return self._send_to_worker(session_id, task)
        if future is not None:
            self._finish_future(session_id, session)
        if session["followups"] >= self.max_followup_rounds:
            return {
                "status": "followup_limit_reached",
                "session_id": session_id,
                "max_followup_rounds": self.max_followup_rounds,
            }
        if self.max_total_cost_usd is not None and self.total_cost_usd >= self.max_total_cost_usd:
            return {"status": "budget_exhausted", "session_id": session_id, "spent_usd": self.total_cost_usd}
        child = session["agent"]
        incoming = self._worker_inbox(session_id, child, session)
        if incoming:
            rendered = json.dumps(incoming, ensure_ascii=False)
            task = (
                f"{task}\n\nMessages received in your agent inbox since your last turn. "
                f"Reply or act on these as relevant, and send any response to the sender "
                f"through the mailbox tool:\n{rendered}"
            )
        if session["budget"] is not None:
            # Child cost is cumulative; translate remaining incremental budget into
            # an absolute child ceiling without refunding unused allowance elsewhere.
            remaining_total = (self.max_total_cost_usd - self.total_cost_usd
                               if self.max_total_cost_usd is not None else session["budget"] - self._child_cost(child))
            child.max_cost_usd = min(session["budget"], self._child_cost(child) + max(0.0, remaining_total))
        session["followups"] += 1
        if self.async_execution:
            assert self._executor is not None
            session["completion_payload"] = None
            session["future"] = self._executor.submit(
                child.continue_run,
                task,
                max_steps=self.max_followup_steps,
            )
            return self._running_payload(session_id, session)
        try:
            result = child.continue_run(task, max_steps=self.max_followup_steps)
            session["worker_cursor"] = max(
                session["worker_cursor"], self._worker_cursor(child)
            )
        except Exception as error:
            payload = {"status": "error", "error": f"{type(error).__name__}: {error}", "session_id": session_id}
            self._record_cost(child, payload, session)
            self.results.append(payload)
            return payload
        return self._make_payload(
            session_id,
            child,
            result,
            session=session,
            messages=self._pending_messages(),
        )

    def _running_payload(self, session_id: str, session: dict) -> dict:
        return {
            "status": "running",
            "session_id": session_id,
            "messages": self._pending_messages(),
            "poll_hint": (
                "Do other independent work first. Poll occasionally—not in a tight loop. "
                "Prefer action='message' with a concrete evidence demand while it runs."
            ),
        }

    def _send_to_worker(
        self, session_id: str, content: str, reply_to: int | None = None
    ) -> dict:
        if self.mailbox is None or self.mailbox_id is None or self.parent_agent_id is None:
            return {"status": "error", "session_id": session_id, "error": "worker messaging is unavailable"}
        try:
            message = self.mailbox.send(
                self.mailbox_id,
                self.parent_agent_id,
                session_id,
                content,
                thread_id=session_id,
                reply_to=reply_to,
            )
        except (OSError, ValueError) as error:
            return {"status": "error", "session_id": session_id, "error": str(error)}
        session = self._sessions[session_id]
        future = session.get("future")
        if future is not None and not future.done():
            return {
                "status": "running",
                "session_id": session_id,
                "message": message,
                "queued": True,
            }
        # A completed worker will read the queued message on its next bounded turn.
        return {
            "status": "message_queued",
            "session_id": session_id,
            "message": message,
            "poll_hint": "Call subagent with action='poll' to check worker state, or action='continue' for a bounded reply turn.",
        }

    def _poll(self, session_id: str) -> dict:
        import time

        session = self._sessions[session_id]
        future = session.get("future")
        still_running = future is not None and not future.done()
        now = time.monotonic()
        last_poll = session.get("last_poll_at")
        if (
            still_running
            and self.min_poll_interval_sec > 0
            and isinstance(last_poll, (int, float))
            and (now - last_poll) < self.min_poll_interval_sec
        ):
            payload = self._running_payload(session_id, session)
            payload["poll_hint"] = (
                "Polled too soon. Do other independent work, then poll again; "
                "prefer action='message' with a concrete evidence demand."
            )
            return payload
        session["last_poll_at"] = now
        if still_running:
            return self._running_payload(session_id, session)
        if future is not None:
            self._finish_future(session_id, session)
        payload = session.get("completion_payload")
        if payload is None:
            return {"status": "error", "session_id": session_id, "error": "worker result unavailable"}
        # After follow-up limits, nudge the parent to stop continuing and take over.
        if (
            isinstance(payload, dict)
            and session.get("followups", 0) >= self.max_followup_rounds
        ):
            payload = {
                **payload,
                "poll_hint": (
                    "Follow-up limit reached for this worker. Stop continue/poll loops; "
                    "integrate yourself using mailbox evidence and your own checks."
                ),
            }
        new_messages = self._pending_messages()
        if new_messages:
            payload = {**payload, "messages": new_messages}
        return payload

    def _finish_future(self, session_id: str, session: dict) -> None:
        if session.get("completion_payload") is not None:
            return
        future: Future = session["future"]
        child = session["agent"]
        try:
            result = future.result()
        except Exception as error:
            payload = {"status": "error", "error": f"{type(error).__name__}: {error}", "session_id": session_id}
            self._record_cost(child, payload, session)
            self.results.append(payload)
        else:
            session["worker_cursor"] = max(
                session["worker_cursor"], self._worker_cursor(child)
            )
            payload = self._make_payload(
                session_id,
                child,
                result,
                session=session,
            )
        session["future"] = None
        session["completion_payload"] = payload

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop accepting child work and optionally wait for active workers."""
        if self._executor is not None:
            self._executor.shutdown(wait=wait, cancel_futures=False)
            self._executor = None

    @staticmethod
    def _mailbox_tool(child: BaseAgent):
        tools = getattr(child, "tools", None)
        if isinstance(tools, dict):
            return tools.get("mailbox")
        return None

    def _worker_cursor(self, child: BaseAgent) -> int:
        tool = self._mailbox_tool(child)
        cursor = getattr(tool, "last_received_id", 0)
        return cursor if isinstance(cursor, int) and not isinstance(cursor, bool) else 0

    def _worker_inbox(
        self, session_id: str, child: BaseAgent, session: dict
    ) -> list[dict]:
        """Collect messages for a worker before its next bounded turn."""
        if self.mailbox is None or self.mailbox_id is None:
            return []
        try:
            messages = self.mailbox.receive(
                self.mailbox_id, session_id, session["worker_cursor"], 100
            )
        except (OSError, ValueError):
            return []
        if messages:
            session["worker_cursor"] = max(message["id"] for message in messages)
            tool = self._mailbox_tool(child)
            if tool is not None and hasattr(tool, "last_received_id"):
                tool.last_received_id = max(
                    tool.last_received_id, session["worker_cursor"]
                )
        return messages

    def _pending_messages(self) -> list[dict]:
        """Return newly arrived worker messages for the parent to answer."""
        if self.mailbox is None or self.mailbox_id is None or self.parent_agent_id is None:
            return []
        cursor = max(
            self._parent_cursor,
            getattr(self.parent_mailbox_tool, "last_received_id", 0),
        )
        try:
            messages = self.mailbox.receive(
                self.mailbox_id, self.parent_agent_id, cursor, 100
            )
        except (OSError, ValueError):
            return []
        if messages:
            cursor = max(message["id"] for message in messages)
            if self.parent_mailbox_tool is not None:
                self.parent_mailbox_tool.last_received_id = max(
                    self.parent_mailbox_tool.last_received_id, cursor
                )
        active_children = {
            str(getattr(session["agent"], "agent_id", session_id))
            for session_id, session in self._sessions.items()
        }
        return [
            message
            for message in messages
            if message.get("sender") in active_children
            and message.get("recipient") in {self.parent_agent_id, "*"}
        ]

    def _make_payload(
        self,
        session_id: str,
        child: BaseAgent,
        result,
        *,
        session: dict | None = None,
        messages: list[dict] | None = None,
    ) -> dict:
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
        if messages:
            payload["messages"] = messages
        self._record_cost(child, payload, session)
        rendered = json.dumps(payload, ensure_ascii=False, default=str)
        if len(rendered) > self.max_result_chars:
            # Limit the output preview without changing the worker's outcome.
            # Consumers such as work items use status to decide whether the
            # worker returned evidence that can be reviewed.
            payload.pop("messages", None)
            content = result.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, default=str)
            payload["result_truncated"] = True
            preview = {"role": result.get("role"), "content": ""}
            payload["result"] = preview
            suffix = "...[truncated]"
            overhead = len(json.dumps(payload, ensure_ascii=False, default=str))
            available = max(0, self.max_result_chars - overhead)
            if len(json.dumps(content, ensure_ascii=False)) - 2 <= available:
                preview["content"] = content
            elif available >= len(suffix):
                left, right = 0, min(len(content), available - len(suffix))
                while left < right:
                    mid = (left + right + 1) // 2
                    if len(json.dumps(content[:mid] + suffix, ensure_ascii=False)) - 2 <= available:
                        left = mid
                    else:
                        right = mid - 1
                preview["content"] = content[:left] + suffix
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
