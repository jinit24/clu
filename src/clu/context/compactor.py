from __future__ import annotations

from clu.context.budget import context_budget_message, estimate_tokens

CLEARED_TOOL_OUTPUT = "[This tool output has been removed.]"
# Claude Code's microcompact keeps a handful of recent tool results and
# replaces the older ones. Five matches that keep-last-N rule.
TOOL_RESULTS_TO_KEEP = 5
# After a full handoff, keep a short tail of recent turns so the model does
# not lose the immediate next step while still dropping bulk tool noise.
RECENT_TURNS_TO_KEEP = 4
# Keep the original task plus this many later user nudges (early-exit, etc.).
RECENT_USER_MESSAGES_TO_KEEP = 2
# Codex compacts once history reaches about 90% of the usable input window.
AUTO_COMPACT_FRACTION = 0.9
_COMPACTABLE_TOOLS = frozenset({"bash", "shell", "grep", "rg", "read", "find", "ls", "glob"})
_HANDOFF_INSTRUCTION = (
    "You are performing a context checkpoint compaction. "
    "Write a handoff for the model that will resume this task. Include: "
    "(1) the acceptance criteria and required output paths/formats from the "
    "original task, especially any 'all'/'must'/'exactly' constraints; "
    "(2) progress and decisions so far; "
    "(3) what was verified vs only attempted; "
    "(4) the single next step. "
    "Do not repeat tool output. Do not invent requirements."
)
_HANDOFF_PREFIX = "Context handoff:"
_ORIGINAL_TASK_PREFIX = "Original task (authoritative):"


class ContextCompactor:
    """Project stored history into the messages one model call should read.

    The stored list is not changed. ``cost_usd`` is the handoff cost of the
    most recent ``compact`` call, and is zero when no summary was needed.
    """

    def __init__(
        self,
        model,
        *,
        tool_results_to_keep: int = TOOL_RESULTS_TO_KEEP,
        recent_turns_to_keep: int = RECENT_TURNS_TO_KEEP,
        recent_user_messages_to_keep: int = RECENT_USER_MESSAGES_TO_KEEP,
    ):
        self.model = model
        self.cost_usd = 0.0
        self.tool_results_to_keep = max(1, tool_results_to_keep)
        self.recent_turns_to_keep = max(0, recent_turns_to_keep)
        self.recent_user_messages_to_keep = max(0, recent_user_messages_to_keep)

    def compact(self, messages: list[dict], force: bool = False) -> list[dict]:
        self.cost_usd = 0.0
        # Most turns need no history mutation. Shallow-copy the message shells
        # and copy only tool payloads that microcompaction actually edits;
        # deep-copying the entire transcript on every model request scales badly.
        indexes = [index for index, message in enumerate(messages) if _is_compactable(message)]
        stale_indexes = indexes[: -self.tool_results_to_keep]
        if not stale_indexes:
            # The overwhelmingly common path has no mutation: reuse the input
            # transcript and avoid allocating a second list of message dicts.
            projected = messages
        else:
            projected = list(messages)
            for index in stale_indexes:
                message = dict(messages[index])
                message["content"] = _cleared_tool_content(message.get("content"))
                projected[index] = message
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

    def _auto_compact(self, messages: list[dict]) -> list[dict]:
        response = self.model.call(_summary_transcript(messages))
        self.cost_usd = (response.get("extra") or {}).get("cost_usd", 0.0)
        summary = response.get("content")
        if not isinstance(summary, str) or not summary.strip():
            summary = "Older tool output was removed. Re-run a command to fetch it."

        # Keep standing instructions, drop prior handoff system blobs.
        systems = [
            message
            for message in messages
            if message.get("role") == "system" and not _is_handoff_system(message)
        ]
        users = [message for message in messages if message.get("role") == "user"]
        first_user = users[0] if users else None
        later_users = users[1:]
        if self.recent_user_messages_to_keep == 0:
            kept_later_users = []
        else:
            kept_later_users = later_users[-self.recent_user_messages_to_keep :]

        projected: list[dict] = list(systems)
        projected.append({"role": "system", "content": f"{_HANDOFF_PREFIX}\n{summary.strip()}"})
        if first_user is not None:
            projected.append(_pinned_task_message(first_user))
        projected.extend(dict(message) for message in kept_later_users)

        # Short recent assistant/tool tail for continuity (not the bulk history).
        if self.recent_turns_to_keep:
            tail = [
                message
                for message in messages
                if message.get("role") in {"assistant", "tool"}
            ][-self.recent_turns_to_keep :]
            projected.extend(dict(message) for message in tail)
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
        user_text = [message for message in messages if message.get("role") == "user"]
        # System instructions are fixed model overhead; reject impossible user
        # input only when the user-provided task alone cannot fit.
        return estimate_tokens(user_text) > limit


def _pinned_task_message(first_user: dict) -> dict:
    content = first_user.get("content", "")
    text = content if isinstance(content, str) else str(content)
    if text.startswith(_ORIGINAL_TASK_PREFIX):
        return dict(first_user)
    return {"role": "user", "content": f"{_ORIGINAL_TASK_PREFIX}\n{text}"}


def _is_handoff_system(message: dict) -> bool:
    content = message.get("content", "")
    return isinstance(content, str) and content.startswith(_HANDOFF_PREFIX)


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
