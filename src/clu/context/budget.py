from __future__ import annotations

import json


def estimate_tokens(messages: list[dict]) -> int:
    """Rough token count from serialized history. About four characters per token."""
    return len(json.dumps(messages, default=str)) // 4



def context_budget_message(messages: list[dict], model) -> dict | None:
    """Describe the approximate remaining input budget for this request."""
    window = getattr(model, "context_window_tokens", None)
    max_input = getattr(model, "max_input_tokens", None)
    if not isinstance(window, int) or not isinstance(max_input, int):
        return None
    used = estimate_tokens(messages)
    return {
        "role": "system",
        "content": (
            f"Context window is {window} tokens. Maximum input is {max_input} tokens. "
            f"This history is about {used} tokens, leaving about "
            f"{max(max_input - used, 0)} input tokens."
        ),
    }
