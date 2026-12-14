"""Transient-failure detection and exponential-backoff retries for long runs."""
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
