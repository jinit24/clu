from __future__ import annotations

import logging
import traceback

from clu import Context, Model, Tool
from clu.crashes import format_lesson, latest_unread, mark_read, record_crash
from clu.agents.task_policy import (
    code_edit_before_register_reason,
    nudge_for_reason,
    premature_finish_reason,
)
from clu.context import InMemoryContext
from clu.prompts import BASE_AGENT_SYSTEM_PROMPT
from clu.resilience import call_with_retries, is_transient_error
from clu.tools.registry import ToolRegistry


class BaseAgent:
    def __init__(
        self,
        model: Model,
        tools: list[Tool],
        max_cost: float = 10.0,
        context: Context | None = None,
        compactor=None,
        system_prompt: str = BASE_AGENT_SYSTEM_PROMPT,
        tool_directory: str | None = None,
        max_early_exit_nudges: int = 3,
        model_max_retries: int = 5,
        model_retry_base_delay_sec: float = 1.0,
        model_retry_max_delay_sec: float = 60.0,
    ):
        self.model = model
        self.tool_registry = ToolRegistry(tools, directory=tool_directory)
        # Compatibility for callers that decorate or inspect the built-in tools.
        self.tools = self.tool_registry._tools
        self.context: Context = context if context is not None else InMemoryContext()
        self.system_prompt = system_prompt
        self.compactor = compactor
        self.tool_call_history: list[dict] = []
        self.logger = logging.getLogger("agent")
        self.cost_usd = 0.0
        self.max_cost_usd = max_cost
        self.loop_count = 0
        self.max_loop_count = 5
        self.max_early_exit_nudges = max_early_exit_nudges
        # Outer retries around each model turn so a single timeout/5xx does not
        # kill a long multi-step run. Nested with OpenAIModel's own retries.
        self.model_max_retries = model_max_retries
        self.model_retry_base_delay_sec = model_retry_base_delay_sec
        self.model_retry_max_delay_sec = model_retry_max_delay_sec
        self._active_task = ""
        self._early_exit_nudges = 0

    def add_to_context(self, *messages: dict) -> list[dict]:
        self.logger.debug(messages)  # set log level to debug to see
        self.context.add(*messages)
        return list(messages)

    def run(self, task: str = "") -> dict:
        self.context.clear()
        self.tool_call_history = []
        self.loop_count = 0
        self._active_task = task
        self._early_exit_nudges = 0
        result: dict | list[dict] = {}
        try:
            self.add_to_context(
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": task},
            )
            self._replay_crash_lesson()
            while self.loop_count < self.max_loop_count:
                if self.cost_usd >= self.max_cost_usd:
                    result = {"role": "exit", "content": "CostLimitExceeded", "cost_usd": self.cost_usd}
                    break
                result = self.step()
                if isinstance(result, dict):
                    break
            else:
                result = {"role": "exit", "content": "MaxLoopCountExceeded", "result": result}
        except Exception as error:
            result = {"role": "exit", "content": f"Run failed ({type(error).__name__}): {error}"}
            self._record_failure(result, error)
        if isinstance(result, dict) and result.get("role") == "exit":
            self._save_checkpoint()
        return result

    def _record_failure(self, result: dict, error: Exception) -> None:
        """Best-effort error transcript/crash record; preserve the live exception."""
        try:
            messages = self.context.messages()
            if not messages or messages[-1] != result:
                self.add_to_context(result)
        except Exception as save_error:
            self.logger.error("Could not save error to conversation: %s", save_error)
        try:
            session_path = getattr(self.context, "path", None)
            record_crash(
                tool="agent",
                command=self._active_task or None,
                error=f"{type(error).__name__}: {error}",
                traceback=traceback.format_exc(),
                cwd=self._repo_root(),
                session=str(session_path) if session_path is not None else None,
            )
        except Exception as save_error:
            self.logger.error("Could not save crash report: %s", save_error)

    def _save_checkpoint(self) -> None:
        store = getattr(self, "checkpoint_store", None)
        if store is None:
            return
        try:
            checkpoint, cost = store.update(self.model, self.context.messages(), store.load())
            self.cost_usd += cost
        except Exception as exc:
            # The transcript remains the source of truth even if optional
            # model-generated checkpointing is unavailable.
            self.logger.warning("Could not update session checkpoint: %s", exc)

    def _repo_root(self) -> str | None:
        for tool in self.tools:
            cwd = getattr(tool, "cwd", None)
            if cwd:
                return str(cwd)
        return None

    def step(self) -> dict | list[dict]:
        """Query the LM, execute actions."""
        try:
            model_call_response = self.query()
        except Exception as error:
            model_call_response = {
                "role": "exit",
                "content": f"Model call failed ({type(error).__name__}): {error}",
            }
            self._record_failure(model_call_response, error)
        if isinstance(model_call_response, dict) and model_call_response.get("role") == "exit":
            self.logger.error("Agent stopped cleanly: %s", model_call_response.get("content", "unknown error"))
            return model_call_response
        try:
            return self._process_model_response(model_call_response)
        except Exception as error:
            failure = {"role": "exit", "content": f"Agent step failed ({type(error).__name__}): {error}"}
            self._record_failure(failure, error)
            return failure

    def _process_model_response(self, model_call_response: dict) -> dict | list[dict]:
        repo_root = self._repo_root()
        if model_call_response.get("tool_calls"):
            block = code_edit_before_register_reason(
                self._active_task,
                model_call_response.get("tool_calls", []),
                self.context.messages(),
                repo_root=repo_root,
                tool_call_history=self.tool_call_history,
                nudge_count=self._early_exit_nudges,
                max_nudges=self.max_early_exit_nudges,
            )
            if block:
                self._early_exit_nudges += 1
                nudge_text = nudge_for_reason(block)
                blocked = self._record_blocked_tool_calls(
                    model_call_response.get("tool_calls", []),
                    nudge_text,
                )
                nudge = {"role": "user", "content": nudge_text}
                self.add_to_context(nudge)
                self.logger.info(
                    "Blocked source edit (%s)", block
                )
                return [*blocked, nudge]
            return self.execute_tool_calls(model_call_response)
        reason = None
        if model_call_response.get("role") != "exit":
            reason = premature_finish_reason(
                self._active_task,
                model_call_response,
                self.tool_call_history,
                messages=self.context.messages(),
                repo_root=repo_root,
                nudge_count=self._early_exit_nudges,
                max_nudges=self.max_early_exit_nudges,
            )
        if reason:
            self._early_exit_nudges += 1
            nudge = {"role": "user", "content": nudge_for_reason(reason)}
            self.add_to_context(nudge)
            self.logger.info("Rejected premature finish (%s); nudging to continue", reason)
            return [nudge]
        return model_call_response

    def _record_blocked_tool_calls(self, tool_calls: list[dict], reason: str) -> list[dict]:
        """Reply to native tool calls so the next model turn has matching outputs."""
        results = []
        for tool_call in tool_calls or []:
            result = {
                "role": "tool",
                "name": tool_call.get("name", "tool"),
                "content": {"ok": False, "blocked": True, "reason": reason},
            }
            history_entry = {
                "name": tool_call.get("name", "tool"),
                "args": tool_call.get("args", {}),
                "content": result["content"],
            }
            if "call_id" in tool_call:
                result["call_id"] = tool_call["call_id"]
                history_entry["call_id"] = tool_call["call_id"]
            self.tool_call_history.append(history_entry)
            results.append(result)
        if results:
            self.add_to_context(*results)
        return results

    def query(self) -> dict:
        """Query the model and return model messages. Override to add hooks."""
        self.loop_count += 1
        kwargs = {}
        tool_schemas = self.tool_schemas()
        if tool_schemas:
            kwargs["tools"] = tool_schemas
        messages = self.context.messages()
        if self.compactor is not None:
            messages = self.compactor.compact(messages)
            self.cost_usd += self.compactor.cost_usd

        def _call_model() -> dict:
            return self.model.call(messages, **kwargs)

        message = call_with_retries(
            _call_model,
            max_attempts=self.model_max_retries,
            base_delay_sec=self.model_retry_base_delay_sec,
            max_delay_sec=self.model_retry_max_delay_sec,
            is_retryable=is_transient_error,
            on_retry=self._log_model_retry,
        )
        self.cost_usd += message.get("extra", {}).get("cost_usd", 0.0)
        self.add_to_context(message)
        return message

    def _log_model_retry(self, error: BaseException, attempt: int, delay: float) -> None:
        self.logger.warning(
            "Transient model failure (%s); retry %s/%s in %.1fs",
            type(error).__name__,
            attempt,
            self.model_max_retries - 1,
            delay,
        )

    def tool_schemas(self) -> list[dict]:
        """Return native model tool schemas exposed by configured tools."""
        return self.tool_registry.schemas()

    def execute_tool_calls(self, model_call_response: dict) -> list[dict]:
        """Execute tool calls requested by the model and add results to context."""
        results = []
        for tool_call in model_call_response.get("tool_calls", []):
            name = tool_call["name"]
            args = tool_call.get("args", {})
            try:
                content = self.tool_registry.call(name, args)
            except Exception as error:
                content = self._crash_result(name, args, error)
            # Child model spend is returned by SubagentTool and counts against
            # the orchestrator's budget, not just the child's local budget.
            if name == "subagent" and isinstance(content, dict):
                self.cost_usd += float(content.get("cost_usd", 0.0) or 0.0)
            result = {"role": "tool", "name": name, "content": content}
            history_entry = {"name": name, "args": args, "content": content}
            if "call_id" in tool_call:
                result["call_id"] = tool_call["call_id"]
                history_entry["call_id"] = tool_call["call_id"]
            self.tool_call_history.append(history_entry)
            results.append(result)

        self.add_to_context(*results)
        return results

    def _crash_result(self, name: str, args: dict, error: Exception) -> dict:
        command = args.get("command") if isinstance(args, dict) else None
        session = getattr(self.context, "path", None)
        event = record_crash(
            tool=name,
            command=command if isinstance(command, str) else None,
            error=f"{type(error).__name__}: {error}",
            traceback=traceback.format_exc(limit=12),
            cwd=self._workspace(),
            session=str(session) if session else None,
        )
        return {
            "ok": False,
            "crash": True,
            "error": event["error"],
            "instruction": "This tool call crashed the harness. Repair the cause. Do not repeat the command.",
            "crash_id": event["id"],
        }

    def _replay_crash_lesson(self) -> None:
        workspace = self._workspace()
        if workspace is None:
            return
        event = latest_unread(workspace)
        if event is None:
            return
        lesson = format_lesson(event)
        already = any(
            isinstance(message.get("content"), str) and lesson in message["content"]
            for message in self.context.messages()
        )
        if not already:
            self.add_to_context({"role": "user", "content": lesson})
        mark_read(event["id"])

    def _workspace(self) -> str | None:
        tools = self.tools.values() if isinstance(self.tools, dict) else self.tools
        for tool in tools:
            cwd = getattr(tool, "cwd", None)
            if cwd:
                return str(cwd)
        return None
