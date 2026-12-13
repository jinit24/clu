from __future__ import annotations

from copy import deepcopy

from clu.context.budget import context_budget_message, estimate_tokens

CLEARED_TOOL_OUTPUT = "[This tool output has been removed.]"
# Claude Code's microcompact keeps a handful of recent tool results and
# replaces the older ones. Five matches that keep-last-N rule.
TOOL_RESULTS_TO_KEEP = 5
# Codex compacts once history reaches about 90% of the usable input window.
AUTO_COMPACT_FRACTION = 0.9
_COMPACTABLE_TOOLS = frozenset({"bash", "shell", "grep", "rg", "read", "find", "ls", "glob"})
_HANDOFF_INSTRUCTION = (
    "You are performing a context checkpoint compaction. "
    "Write a handoff for the model that will resume this task: "
    "progress, decisions, constraints, and the next step. "
    "Do not repeat tool output."
)


class ContextCompactor:
    """Project stored history into the messages one model call should read.

    The stored list is not changed. ``cost_usd`` is the handoff cost of the
    most recent ``compact`` call, and is zero when no summary was needed.
    """

    def __init__(self, model):
        self.model = model
        self.cost_usd = 0.0

    def compact(self, messages: list[dict], force: bool = False) -> list[dict]:
        self.cost_usd = 0.0
        projected = deepcopy(messages)
        self._microcompact(projected)
        if self._standing_text_exceeds_budget(projected):
            raise ValueError(
                "Conversation history exceeds the model input budget even after "
                "compacting tool outputs; reduce the task/history or increase max_input_tokens."
            )
        if force or self._needs_auto_compact(projected):
            projected = self._auto_compact(projected)
        if self._standing_text_exceeds_budget(projected):
            raise ValueError(
                "Conversation history exceeds the model input budget even after "
                "compacting tool outputs; reduce the task/history or increase max_input_tokens."
            )
        note = context_budget_message(projected, self.model)
        if note is not None:
            projected.append(note)
        return projected

    def _microcompact(self, messages: list[dict]) -> None:
        indexes = [index for index, message in enumerate(messages) if _is_compactable(message)]
        for index in indexes[:-TOOL_RESULTS_TO_KEEP]:
            messages[index]["content"] = _cleared_tool_content(messages[index].get("content"))

    def _auto_compact(self, messages: list[dict]) -> list[dict]:
        response = self.model.call(_summary_transcript(messages))
        self.cost_usd = (response.get("extra") or {}).get("cost_usd", 0.0)
        summary = response.get("content")
        if not isinstance(summary, str) or not summary.strip():
            summary = "Older tool output was removed. Re-run a command to fetch it."
        projected = [message for message in messages if message.get("role") == "system"]
        projected.append({"role": "system", "content": "Context handoff:\n" + summary.strip()})
        projected.extend(message for message in messages if message.get("role") == "user")
        return projected

    def _needs_auto_compact(self, messages: list[dict]) -> bool:
        limit = _max_input(self.model)
        if limit is None:
            return False
        # System prompts are fixed request overhead and must not by themselves
        # trigger a summarization call. The standalone user-input guard handles
        # tasks that cannot fit at all; compact accumulated conversation history.
        history = [message for message in messages if message.get("role") != "system"]
        return estimate_tokens(history) > int(limit * AUTO_COMPACT_FRACTION)

    def _standing_text_exceeds_budget(self, messages: list[dict]) -> bool:
        limit = _max_input(self.model)
        if limit is None:
            return False
        standing = [message for message in messages if message.get("role") in {"system", "user"}]
        user_text = [message for message in messages if message.get("role") == "user"]
        # System instructions are fixed model overhead; reject impossible user
        # input only when the user-provided task alone cannot fit.
        return estimate_tokens(user_text) > limit


def _summary_transcript(messages: list[dict]) -> list[dict]:
    transcript = []
    for message in messages:
        role = message.get("role")
        if role == "tool":
            content = message.get("content")
            command = content.get("command", "") if isinstance(content, dict) else ""
            transcript.append(
                {
                    "role": "user",
                    "content": f"Tool {message.get('name', 'tool')} ran `{command}`. Output omitted.",
                }
            )
            continue
        if role == "assistant":
            text = message.get("content") if isinstance(message.get("content"), str) else ""
            transcript.append({"role": "assistant", "content": text})
            continue
        content = message.get("content", "")
        transcript.append({"role": role, "content": content if isinstance(content, str) else ""})
    transcript.append({"role": "user", "content": _HANDOFF_INSTRUCTION})
    return transcript


def _max_input(model) -> int | None:
    limit = getattr(model, "max_input_tokens", None)
    if isinstance(limit, int) and limit >= 0:
        return limit
    return None


def _is_compactable(message: dict) -> bool:
    return message.get("role") == "tool" and message.get("name") in _COMPACTABLE_TOOLS


def _cleared_tool_content(content):
    if isinstance(content, dict):
        cleared = dict(content)
        if "stdout" in cleared:
            cleared["stdout"] = CLEARED_TOOL_OUTPUT
        if isinstance(cleared.get("stderr"), str) and cleared["stderr"]:
            cleared["stderr"] = CLEARED_TOOL_OUTPUT
        return cleared
    return CLEARED_TOOL_OUTPUT
