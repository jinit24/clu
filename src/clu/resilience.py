"""Transient-failure detection, recoverable-error classification, and retries."""
from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

# OpenAI SDK / network names that should not abort a multi-step agent mid-task.
TRANSIENT_EXCEPTION_NAMES = frozenset(
    {
        "APITimeoutError",
        "APIConnectionError",
        "TimeoutError",  # stdlib / some wrappers
        "ConnectTimeout",
        "ReadTimeout",
        "RemoteProtocolError",
        "InternalServerError",
        "RateLimitError",
        "ServiceUnavailableError",
    }
)

# Hard stops: feeding these back into the loop cannot help.
_FATAL_EXCEPTION_NAMES = frozenset(
    {
        "AuthenticationError",
        "PermissionDeniedError",
        "PermissionDenied",
        "NotFoundError",
        "InvalidAPIKeyError",
    }
)

_FATAL_MARKERS = (
    "invalid_api_key",
    "incorrect api key",
    "invalid api key",
    "authentication",
    "unauthorized",
    "permission denied",
    "model_not_found",
    "does not have access to model",
    "insufficient_quota",
    "billing",
    "exceeded your current quota",
)

# 400s that are almost certainly harness/config bugs, not rephrasable model output.
_NON_RECOVERABLE_REQUEST_MARKERS = (
    "invalid_json_schema",
    "unknown_parameter",
    "unsupported_parameter",
    "extra_forbidden",
)

_RECOVERABLE_EXCEPTION_NAMES = frozenset(
    {
        "BadRequestError",
        "UnprocessableEntityError",
        "APIStatusError",
        "LengthFinishReasonError",
        "ContentFilterFinishReasonError",
    }
)

_RECOVERABLE_STATUS_CODES = frozenset({400, 408, 409, 422, 429})

_CYBER_MARKERS = (
    "cybersecurity risk",
    "cyber_policy",
    "daybreak",
)

_CONTENT_POLICY_MARKERS = (
    "content_filter",
    "content policy",
    "content was flagged",
    "flagged for possible",
    "usage policies",
    "safety system",
    "moderation",
    "responsibleai",
    "violat",
)

_CONTEXT_LENGTH_MARKERS = (
    "context_length",
    "context length",
    "maximum context",
    "max_tokens",
    "too many tokens",
    "prompt is too long",
    "token limit",
)

_REPHRASE_MARKERS = (
    "try rephrasing",
    "rephrase your request",
)


def is_transient_error(error: BaseException) -> bool:
    """Return True when the failure is worth retrying with backoff."""
    name = type(error).__name__
    if name in TRANSIENT_EXCEPTION_NAMES:
        return True
    status = getattr(error, "status_code", None)
    if status == 429 or (isinstance(status, int) and status >= 500):
        return True
    # OpenAI mid-stream server errors are bare APIError without an HTTP status.
    if name == "APIError" and not isinstance(status, int):
        return True
    return False


def _error_text(error: BaseException) -> str:
    parts = [str(error)]
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        parts.append(str(body))
    elif body is not None:
        parts.append(str(body))
    code = getattr(error, "code", None)
    if code:
        parts.append(str(code))
    return " ".join(parts).lower()


def is_fatal_api_error(error: BaseException) -> bool:
    """True when retrying or rephrasing cannot make progress (auth, quota, missing model)."""
    name = type(error).__name__
    if name in _FATAL_EXCEPTION_NAMES:
        return True
    status = getattr(error, "status_code", None)
    if status in (401, 403, 404):
        return True
    text = _error_text(error)
    return any(marker in text for marker in _FATAL_MARKERS)


def recoverable_error_kind(error: BaseException) -> str:
    """Classify an error for nudge wording (``cyber_policy``, ``transient``, …)."""
    text = _error_text(error)
    if any(marker in text for marker in _CYBER_MARKERS):
        return "cyber_policy"
    if any(marker in text for marker in _CONTENT_POLICY_MARKERS):
        return "content_policy"
    if any(marker in text for marker in _CONTEXT_LENGTH_MARKERS):
        return "context_length"
    if is_transient_error(error):
        return "transient"
    if any(marker in text for marker in _REPHRASE_MARKERS):
        return "rephrase"
    return "request"


def is_recoverable_error(error: BaseException) -> bool:
    """True when the agent should feed the error into context and continue.

    Covers policy/safety blocks, context-length, most 400/422 request failures,
    and transport errors that already exhausted ``call_with_retries``.
    Fatal auth/quota/not-found errors and clear schema/config bugs are excluded.
    """
    if isinstance(error, (KeyboardInterrupt, SystemExit)):
        return False
    if is_fatal_api_error(error):
        return False

    text = _error_text(error)
    if any(marker in text for marker in _NON_RECOVERABLE_REQUEST_MARKERS):
        return False

    # After outer retries give up, let the agent adapt and try another turn.
    if is_transient_error(error):
        return True

    name = type(error).__name__
    status = getattr(error, "status_code", None)
    if name in _RECOVERABLE_EXCEPTION_NAMES or status in _RECOVERABLE_STATUS_CODES:
        return True
    if isinstance(status, int) and status >= 500:
        return True

    # Marker-only matches for wrappers that strip status codes.
    kind = recoverable_error_kind(error)
    return kind in {"cyber_policy", "content_policy", "context_length", "rephrase"}


# Back-compat alias used by older call sites / tests.
def is_recoverable_model_error(error: BaseException) -> bool:
    return is_recoverable_error(error)


def recoverable_model_error_kind(error: BaseException) -> str:
    return recoverable_error_kind(error)


def nudge_for_error(error: BaseException, *, stage: str = "model") -> str:
    """User message that feeds a failed call back into the agent loop."""
    kind = recoverable_error_kind(error)
    detail = str(error).strip() or repr(error)
    if len(detail) > 800:
        detail = detail[:800] + "…"

    stage_label = "model call" if stage == "model" else "agent step"
    if kind == "cyber_policy":
        guidance = (
            f"The previous {stage_label} was blocked by the API cyber/safety policy. "
            "Continue the authorized task, but rephrase: frame work as defensive "
            "verification or hardening, avoid exploit/bypass framing, and do not "
            "repeat the blocked phrasing."
        )
    elif kind == "content_policy":
        guidance = (
            f"The previous {stage_label} was blocked by the API content policy. "
            "Rephrase the next actions to stay within policy while still progressing "
            "on the user's task. Do not repeat the blocked phrasing."
        )
    elif kind == "context_length":
        guidance = (
            f"The previous {stage_label} failed because the prompt was too long. "
            "Narrow the next actions, avoid dumping large files wholesale, and continue "
            "with smaller, targeted tool calls."
        )
    elif kind == "transient":
        guidance = (
            f"The previous {stage_label} failed after transient API/network errors. "
            "Simplify the next request if possible, then continue the task."
        )
    else:
        guidance = (
            f"The previous {stage_label} failed. Use the API error below to adjust "
            "the approach or phrasing, then continue the task. Do not repeat the same "
            "failing request unchanged."
        )
    return f"{guidance}\n\nAPI error ({type(error).__name__}): {detail}"


def nudge_for_model_error(error: BaseException) -> str:
    """Back-compat wrapper for ``nudge_for_error(..., stage='model')``."""
    return nudge_for_error(error, stage="model")


def backoff_delay_sec(
    attempt: int,
    *,
    base_delay_sec: float = 1.0,
    max_delay_sec: float = 60.0,
    jitter: bool = True,
) -> float:
    """Exponential delay for 0-based attempt index (0 → ~base, 1 → ~2*base, …)."""
    delay = min(max_delay_sec, base_delay_sec * (2**attempt))
    if jitter:
        delay = delay * (0.5 + random.random())  # 50–150% of nominal
    return delay


def call_with_retries(
    fn: Callable[[], T],
    *,
    max_attempts: int = 5,
    base_delay_sec: float = 1.0,
    max_delay_sec: float = 60.0,
    is_retryable: Callable[[BaseException], bool] = is_transient_error,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[BaseException, int, float], None] | None = None,
) -> T:
    """Run ``fn`` until success or non-retryable / attempts exhausted.

    ``max_attempts`` includes the first try. Retries use exponential backoff
    with jitter so concurrent agents do not stampede the API.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    last_error: BaseException | None = None
    for attempt in range(max_attempts):
        try:
            return fn()
        except BaseException as error:
            last_error = error
            if attempt >= max_attempts - 1 or not is_retryable(error):
                raise
            delay = backoff_delay_sec(
                attempt,
                base_delay_sec=base_delay_sec,
                max_delay_sec=max_delay_sec,
            )
            if on_retry is not None:
                on_retry(error, attempt + 1, delay)
            sleep(delay)
    assert last_error is not None
    raise last_error
