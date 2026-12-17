"""Run budgets: spend until cost and/or wall-clock time is exhausted."""

from __future__ import annotations

import re

_DURATION_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)?\s*$",
    re.IGNORECASE,
)


def parse_duration_seconds(value: str | float | int) -> float:
    """Parse ``30``, ``30s``, ``5m``, or ``1h`` into seconds."""
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        text = str(value).strip()
        match = _DURATION_RE.match(text)
        if not match:
            raise ValueError(
                f"invalid duration {value!r}; use seconds or a suffix like 30s, 5m, 1h"
            )
        amount = float(match.group(1))
        unit = (match.group(2) or "s").lower()
        if unit.startswith("h"):
            seconds = amount * 3600.0
        elif unit.startswith("m"):
            seconds = amount * 60.0
        else:
            seconds = amount
    if seconds <= 0:
        raise ValueError("duration must be positive")
    return seconds


def format_duration(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds >= 3600:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours}h{minutes:02d}m" if minutes else f"{hours}h"
    if seconds >= 60:
        minutes = int(seconds // 60)
        secs = int(seconds % 60)
        return f"{minutes}m{secs:02d}s" if secs else f"{minutes}m"
    return f"{seconds:.0f}s"


def budget_status_line(*, max_cost_usd: float | None, cost_usd: float, max_time_seconds: float | None, elapsed_seconds: float) -> str:
    parts = []
    if max_cost_usd is not None:
        parts.append(f"cost ${cost_usd:.4f}/${max_cost_usd:.4f}")
    if max_time_seconds is not None:
        remaining = max(0.0, max_time_seconds - elapsed_seconds)
        parts.append(
            f"time {format_duration(elapsed_seconds)}/{format_duration(max_time_seconds)} "
            f"({format_duration(remaining)} left)"
        )
    return "; ".join(parts)


BUDGET_BRIEFING = (
    "Spend-budget mode is on. Keep improving while cost/time remain, but do not ignore "
    "real stopping points: if you have verified the requested outcome with tools, or you "
    "honestly report remaining limitations and what blocked further work, you may finish. "
    "Do not ask the user what to do next, and do not stop on a shallow or unverified claim."
)

BUDGET_KEEP_GOING_NUDGE = (
    "Don't ask me — budget remains and this still looks unfinished. Keep going deeper; "
    "better verified results are needed. Use tools. You may stop only after concrete "
    "verification or an honest report of remaining limitations and blockers."
)
