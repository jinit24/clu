"""Mid-run gates for long-running agents that make no useful progress.

Covers: exploration without commitment, verification theater, parallel thrash,
dirty workspace, irreversible dig / recovery thrash, stale-plan retries,
low-value loop burn, goal-fade reminders, and nudge-fatigue hard stop.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from clu.agents.stuck_policy import classify_command, classify_failure
from clu.tools.bash import _looks_mutating

_DEFAULT_WINDOW = 12
_EXPLORE_HIT_THRESHOLD = 6
_VERIFY_HIT_THRESHOLD = 3
_PARALLEL_POLL_THRESHOLD = 4
_DIRTY_HIT_THRESHOLD = 3
_IRREVERSIBLE_WINDOW = 10
_STALE_FAIL_THRESHOLD = 3
_GOAL_FADE_EVERY = 8
_LOW_VALUE_LOOP_RATIO = 0.6

_READ_CMD_RE = re.compile(
    r"^\s*(cat|head|tail|less|more|wc|file|stat|od|hexdump|nl|bat)\b",
    re.IGNORECASE,
)
_DESTRUCTIVE_RE = re.compile(
    r"\b(rm\s+(-[a-zA-Z]*f|[a-zA-Z]*rf)|shred\b|dd\s+if=|git\s+reset\s+--hard|"
    r"git\s+clean\s+-[a-zA-Z]*f|truncate\s+-s\s*0)\b",
    re.IGNORECASE,
)
_DIRTY_MARKERS = (
    "you have unmerged paths",
    "fix conflicts and then",
    "unmerged paths",
    "both modified:",
    "<<<<<<<",
    ">>>>>>>",
    "conflict (",
    "fix the conflicts",
)
_PROCESS_DIRTY_MARKERS = (
    "address already in use",
    "bind: address already in use",
    "port is already allocated",
    "another instance is running",
    "lock is held",
    "pid file already",
    "already running",
    "server is already running",
    "failed to bind",
)
_HALF_APPLY_MARKERS = (
    "changes not staged for commit",
    "changes to be committed",
    "modified:",
    "untracked files:",
    "your branch is ahead",
)
_RESOLVE_RE = re.compile(
    r"\b(git\s+(add|commit|merge\s+--abort|rebase\s+--abort|checkout\s+--theirs|"
    r"checkout\s+--ours|restore\s+--staged)|"
    r"pkill\b|killall\b|fuser\s+-k|systemctl\s+(stop|restart))\b",
    re.IGNORECASE,
)

EXPLORE_NUDGE = (
    "Stop exploring without committing. Recent turns were only search/read/"
    "inventory. Make one concrete mutating change toward the task now, or "
    "state a hard blocker with evidence."
)

VERIFY_THEATER_NUDGE = (
    "Stop re-running the same green verification. The check already passed "
    "without an intervening material change. Move on to the next unproven "
    "requirement, or finish with end-to-end evidence."
)

PARALLEL_THRASH_NUDGE = (
    "Stop parallel thrash. Subagents are being polled while the parent is not "
    "executing fixes. Do the next mutating step yourself, send one concrete "
    "ask, or take over—do not busy-poll workers."
)

DIRTY_WORKSPACE_NUDGE = (
    "Stop working on a dirty workspace. Resolve conflicts or half-applied "
    "changes (add+commit / --abort), stop leftover processes holding ports/"
    "locks, then continue from a clean base. Do not layer more edits on chaos."
)

IRREVERSIBLE_DIG_NUDGE = (
    "Stop recovery thrash after a destructive action. Recreate only what the "
    "task needs from a known source (VCS, backup, rewrite), or declare the "
    "data loss blocker. Do not keep deleting or blindly searching."
)

STALE_PLAN_NUDGE = (
    "Your earlier plan is stale: the same failure class or hypothesis keeps "
    "returning after contradictory evidence. Drop that hypothesis, form a new "
    "one from the latest tool output, and try a materially different approach."
)

LOW_VALUE_LOOPS_NUDGE = (
    "Loop budget is burning on low-value work (explore/verify/poll without "
    "progress). Spend the next turns on a mutating fix or an evidence-backed "
    "blocker statement—not more of the same."
)

GOAL_FADE_NUDGE_PREFIX = (
    "Goal reminder — stay aligned with the active task:\n"
)

NUDGE_FATIGUE_EXIT = (
    "ProgressStallExceeded: repeated stuck/oscillation/no-progress patterns "
    "continued after nudge budgets were exhausted."
)

_NUDGES = {
    "explore_no_commit": EXPLORE_NUDGE,
    "verify_theater": VERIFY_THEATER_NUDGE,
    "parallel_thrash": PARALLEL_THRASH_NUDGE,
    "dirty_workspace": DIRTY_WORKSPACE_NUDGE,
    "irreversible_dig": IRREVERSIBLE_DIG_NUDGE,
    "stale_plan": STALE_PLAN_NUDGE,
    "low_value_loops": LOW_VALUE_LOOPS_NUDGE,
}

_BLOCK_WHILE: dict[str, frozenset[str]] = {
    "explore_no_commit": frozenset({"inventory", "search", "read"}),
    "verify_theater": frozenset({"build", "same_command"}),
    "parallel_thrash": frozenset({"subagent_poll"}),
    "dirty_workspace": frozenset({"build", "install"}),
    "irreversible_dig": frozenset({"destructive", "search", "inventory"}),
    "stale_plan": frozenset({"same_command"}),
    "low_value_loops": frozenset({"inventory", "search", "read", "poll", "subagent_poll"}),
}


def _command(entry: dict) -> str:
    args = entry.get("args") or entry.get("arguments") or {}
    if isinstance(args, dict):
        command = args.get("command")
        if isinstance(command, str):
            return command
    return ""


def _exit_code(entry: dict) -> int | None:
    content = entry.get("content")
    if isinstance(content, dict) and "exit_code" in content:
        try:
            return int(content["exit_code"])
        except (TypeError, ValueError):
            return None
    return None


def _blob(entry: dict) -> str:
    content = entry.get("content")
    if isinstance(content, dict):
        parts = []
        for key in ("stdout", "stderr", "error", "status"):
            value = content.get(key)
            if isinstance(value, str):
                parts.append(value)
        return "\n".join(parts).lower()
    if isinstance(content, str):
        return content.lower()
    return ""


def _cmd_fingerprint(command: str) -> str:
    normalized = re.sub(r"\s+", " ", command).strip().lower()
    return hashlib.sha1(normalized.encode()).hexdigest()[:16]


def _is_mutating(entry: dict) -> bool:
    name = entry.get("name") or entry.get("tool")
    if name != "bash":
        return False
    command = _command(entry)
    # `2>/dev/null` alone should not count as a world-changing mutate.
    stripped = re.sub(r"(?:\d*)>\s*/dev/null", "", command)
    stripped = re.sub(r"\d*>&\d+", "", stripped)
    return _looks_mutating(stripped)


def _is_destructive(entry: dict) -> bool:
    return bool(_DESTRUCTIVE_RE.search(_command(entry)))


def _is_resolve(entry: dict) -> bool:
    return bool(_RESOLVE_RE.search(_command(entry)))


def _is_explore(entry: dict) -> bool:
    kind = classify_command(entry)
    if kind in {"inventory", "search"}:
        return True
    command = _command(entry)
    if not command.strip():
        return False
    if _is_mutating(entry):
        return False
    if kind in {"build", "install", "cleanup", "poll"}:
        return False
    if _READ_CMD_RE.match(command.strip()):
        return True
    # Bare ls / pwd / which count as explore.
    if re.match(r"^\s*(ls|pwd|which|type|env|printenv)\b", command, re.IGNORECASE):
        return True
    return False


def _action_kind(entry: dict) -> str | None:
    if _is_destructive(entry):
        return "destructive"
    kind = classify_command(entry)
    if kind:
        return kind
    if _READ_CMD_RE.match(_command(entry).strip()):
        return "read"
    if _is_explore(entry):
        return "read"
    return None


def _dirty_signal(entry: dict) -> bool:
    blob = _blob(entry)
    return any(marker in blob for marker in _DIRTY_MARKERS)


def _process_dirty_signal(entry: dict) -> bool:
    blob = _blob(entry)
    return any(marker in blob for marker in _PROCESS_DIRTY_MARKERS)


def _half_apply_signal(entry: dict) -> bool:
    blob = _blob(entry)
    return any(marker in blob for marker in _HALF_APPLY_MARKERS)


def _failure_theme(entry: dict) -> str | None:
    """Coarse hypothesis key: failure class, else distinctive error stem."""
    class_name = classify_failure(entry)
    if class_name:
        return f"class:{class_name}"
    if _exit_code(entry) in (None, 0) and not classify_failure(entry):
        return None
    blob = _blob(entry)
    if not blob.strip():
        return None
    # Keep a short distinctive token (path-ish or error keyword) as the theme.
    for token in re.findall(r"[a-z0-9._/-]{4,}", blob):
        if token in {"error", "failed", "failure", "command", "bash", "exit"}:
            continue
        if token.startswith("/"):
            return f"path:{token[:80]}"
        if "error" in token or "fail" in token:
            return f"err:{token[:80]}"
    command = _command(entry).strip().lower()
    if command:
        return f"cmd:{_cmd_fingerprint(command)}"
    return None


def progress_pattern_reason(
    tool_call_history: list | None,
    *,
    nudge_count: int,
    max_nudges: int,
    loop_count: int = 0,
    max_loop_count: int | None = None,
    window: int = _DEFAULT_WINDOW,
) -> str | None:
    """Return a no-progress reason after tool results, or None."""
    if nudge_count >= max_nudges:
        return None
    history = list(tool_call_history or [])
    if not history:
        return None
    recent = history[-window:]

    # Dirty workspace: conflicts, leftover processes/ports, half-applied trees.
    dirty_hits = sum(1 for entry in recent if _dirty_signal(entry))
    process_hits = sum(1 for entry in recent if _process_dirty_signal(entry))
    half_apply_hits = sum(1 for entry in recent if _half_apply_signal(entry))
    resolve_hits = sum(1 for entry in recent if _is_resolve(entry))
    if dirty_hits >= _DIRTY_HIT_THRESHOLD and resolve_hits == 0:
        return "dirty_workspace"
    if process_hits >= _DIRTY_HIT_THRESHOLD and resolve_hits == 0:
        return "dirty_workspace"
    if half_apply_hits >= _DIRTY_HIT_THRESHOLD and resolve_hits == 0 and any(
        _is_mutating(entry) for entry in recent
    ):
        return "dirty_workspace"

    # Irreversible dig: destructive action then explore/destructive thrash.
    for idx, entry in enumerate(history[-_IRREVERSIBLE_WINDOW:]):
        if not _is_destructive(entry):
            continue
        after = history[-_IRREVERSIBLE_WINDOW:][idx + 1 :]
        if len(after) < 3:
            continue
        explore_after = sum(1 for item in after if _is_explore(item) or _is_destructive(item))
        # Require a non-explore mutate (redirects like `2>/dev/null` can false-trip
        # _looks_mutating on find/rg).
        mutate_repair = sum(
            1
            for item in after
            if _is_mutating(item) and not _is_destructive(item) and not _is_explore(item)
        )
        if explore_after >= 3 and mutate_repair == 0:
            return "irreversible_dig"

    # Parallel thrash: many subagent polls, no parent mutate.
    poll_hits = sum(1 for entry in recent if classify_command(entry) == "subagent_poll")
    parent_mutate = sum(1 for entry in recent if _is_mutating(entry))
    if poll_hits >= _PARALLEL_POLL_THRESHOLD and parent_mutate == 0:
        return "parallel_thrash"

    # Exploration without commitment.
    explore_hits = sum(1 for entry in recent if _is_explore(entry))
    mutate_hits = sum(1 for entry in recent if _is_mutating(entry))
    if explore_hits >= _EXPLORE_HIT_THRESHOLD and mutate_hits == 0:
        return "explore_no_commit"

    # Verification theater: identical green build/check repeated, no mutate between.
    green_fps: list[str] = []
    last_mutate_at = -1
    for i, entry in enumerate(recent):
        if _is_mutating(entry):
            last_mutate_at = i
            green_fps = []
            continue
        kind = classify_command(entry)
        command = _command(entry)
        if kind == "build" or (kind == "poll" and _exit_code(entry) == 0):
            if _exit_code(entry) == 0 and command.strip():
                green_fps.append(_cmd_fingerprint(command))
    if len(green_fps) >= _VERIFY_HIT_THRESHOLD:
        _common_fp, hits = Counter(green_fps).most_common(1)[0]
        if hits >= _VERIFY_HIT_THRESHOLD and last_mutate_at < len(recent) - hits:
            return "verify_theater"

    # Stale plan: same failing command fingerprint OR same failure theme/class
    # returns after intervening other work — clinging to a dead hypothesis.
    fail_fps: set[str] = set()
    fail_themes: set[str] = set()
    saw_other = False
    stale_hits = 0
    for entry in recent:
        command = _command(entry)
        theme = _failure_theme(entry)
        failed = theme is not None
        if failed:
            fp = _cmd_fingerprint(command) if command.strip() else None
            if saw_other and (
                (fp and fp in fail_fps) or (theme in fail_themes)
            ):
                stale_hits += 1
            if fp:
                fail_fps.add(fp)
            fail_themes.add(theme)
        elif _is_mutating(entry) or _is_explore(entry):
            if fail_fps or fail_themes:
                saw_other = True
    if stale_hits >= 2:
        return "stale_plan"

    # Low-value loop burn near the ceiling.
    if max_loop_count and max_loop_count > 0 and loop_count >= max(3, int(max_loop_count * _LOW_VALUE_LOOP_RATIO)):
        low_value = sum(
            1
            for entry in recent
            if _is_explore(entry)
            or classify_command(entry) in {"poll", "subagent_poll", "build"}
        )
        if low_value >= max(4, len(recent) // 2) and mutate_hits <= 1:
            return "low_value_loops"

    return None


def active_progress_reason(
    tool_call_history: list | None,
    *,
    loop_count: int = 0,
    max_loop_count: int | None = None,
) -> str | None:
    return progress_pattern_reason(
        tool_call_history,
        nudge_count=0,
        max_nudges=1,
        loop_count=loop_count,
        max_loop_count=max_loop_count,
    )


def proposed_action_while_no_progress_reason(
    tool_calls: list | None,
    tool_call_history: list | None,
    *,
    nudge_count: int,
    max_nudges: int,
    loop_count: int = 0,
    max_loop_count: int | None = None,
) -> str | None:
    if nudge_count >= max_nudges:
        return None
    stuck = active_progress_reason(
        tool_call_history,
        loop_count=loop_count,
        max_loop_count=max_loop_count,
    )
    if stuck is None:
        return None
    blocked = _BLOCK_WHILE.get(stuck, frozenset())
    if not blocked:
        return None

    recent_fps: set[str] = set()
    for entry in (tool_call_history or [])[-_DEFAULT_WINDOW:]:
        if classify_failure(entry) or _exit_code(entry) not in (None, 0):
            fp = _cmd_fingerprint(_command(entry))
            if fp:
                recent_fps.add(fp)
        if stuck == "verify_theater" and _exit_code(entry) == 0:
            fp = _cmd_fingerprint(_command(entry))
            if fp:
                recent_fps.add(fp)

    for call in tool_calls or []:
        if not isinstance(call, dict):
            continue
        entry = {"name": call.get("name"), "args": call.get("args") or {}, "content": {}}
        kind = _action_kind(entry)
        if kind and kind in blocked:
            return stuck
        if "same_command" in blocked:
            fp = _cmd_fingerprint(_command(entry))
            if fp and fp in recent_fps:
                return stuck
    return None


def goal_fade_reminder(
    active_task: str,
    *,
    loop_count: int,
    last_reminded_loop: int,
    every: int = _GOAL_FADE_EVERY,
) -> str | None:
    """Periodic task reminder so long runs do not lose the goal."""
    task = (active_task or "").strip()
    if not task or every <= 0:
        return None
    if loop_count < every:
        return None
    if loop_count - last_reminded_loop < every:
        return None
    # Keep reminder short; truncate huge tasks.
    clipped = task if len(task) <= 500 else task[:500] + "…"
    return GOAL_FADE_NUDGE_PREFIX + clipped


def nudge_fatigue_should_exit(
    *,
    stuck_nudges: int,
    max_stuck_nudges: int,
    oscillation_nudges: int,
    max_oscillation_nudges: int,
    progress_nudges: int,
    max_progress_nudges: int,
    tool_call_history: list | None,
    loop_count: int = 0,
    max_loop_count: int | None = None,
) -> bool:
    """True when nudge budgets are exhausted and no-progress patterns persist."""
    budgets_exhausted = (
        stuck_nudges >= max_stuck_nudges
        and oscillation_nudges >= max_oscillation_nudges
        and progress_nudges >= max_progress_nudges
    )
    if not budgets_exhausted:
        return False
    # Any active pattern with nudge budgets ignored (active_* uses max_nudges=1).
    from clu.agents.oscillation_policy import active_oscillation_reason
    from clu.agents.stuck_policy import active_stuck_reason

    if active_stuck_reason(tool_call_history):
        return True
    if active_oscillation_reason(tool_call_history):
        return True
    if active_progress_reason(
        tool_call_history,
        loop_count=loop_count,
        max_loop_count=max_loop_count,
    ):
        return True
    return False


def nudge_for_progress_reason(reason: str) -> str:
    return _NUDGES.get(reason, LOW_VALUE_LOOPS_NUDGE)
