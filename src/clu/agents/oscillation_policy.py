"""Detect A↔B flip-flops with no net progress and escalate mid-run.

Unlike stuck_policy (same failure class repeating), this catches successful or
mixed tool turns that bounce between two approaches: alternating commands,
write↔git-undo on one path, or content ping-pong on the same file.
"""

from __future__ import annotations

import hashlib
import re

_DEFAULT_WINDOW = 12
_MIN_CYCLE_PAIRS = 2  # A B A B ⇒ two full cycles

OSCILLATING_NUDGE = (
    "You are flip-flopping between two approaches with no net progress. "
    "Pick one approach and stick with it, or switch to a clearly different "
    "third approach. Do not revert the last change and re-apply the prior one."
)

_HEREDOC_WRITE_RE = re.compile(
    r"""(?:^|[;&|\n])\s*cat\s+>\s*(\S+)\s+<<\s*['"]?(\w+)['"]?\n(.*?)(?:\n\2\b)""",
    re.DOTALL | re.IGNORECASE,
)
_REDIRECT_WRITE_RE = re.compile(
    r"""(?:^|[;&|\n])\s*(?:printf|echo)\b[^;\n]*?>\s*(\S+)""",
    re.IGNORECASE,
)
_TEE_WRITE_RE = re.compile(r"""\btee\s+(?:-a\s+)?(\S+)""", re.IGNORECASE)
_UNDO_RE = re.compile(
    r"""\bgit\s+(?:checkout\s+--|restore)\s+(\S+)""",
    re.IGNORECASE,
)


def _command(entry: dict) -> str:
    args = entry.get("args") or entry.get("arguments") or {}
    if isinstance(args, dict):
        command = args.get("command")
        if isinstance(command, str):
            return command
    return ""


def _cmd_fingerprint(command: str) -> str:
    normalized = re.sub(r"\s+", " ", command).strip().lower()
    return hashlib.sha1(normalized.encode()).hexdigest()[:16]


def _content_hash(text: str) -> str:
    normalized = text.strip()
    return hashlib.sha1(normalized.encode()).hexdigest()[:12]


def _write_events(command: str) -> list[tuple[str, str]]:
    """Return (path, content_fingerprint) for write-like ops in command."""
    events: list[tuple[str, str]] = []
    for match in _HEREDOC_WRITE_RE.finditer(command):
        path, _marker, body = match.group(1), match.group(2), match.group(3)
        events.append((path, _content_hash(body)))
    for match in _REDIRECT_WRITE_RE.finditer(command):
        # Whole command is the content proxy when body isn't separately parsed.
        events.append((match.group(1), _cmd_fingerprint(command)))
    for match in _TEE_WRITE_RE.finditer(command):
        events.append((match.group(1), _cmd_fingerprint(command)))
    return events


def _undo_paths(command: str) -> list[str]:
    return [match.group(1) for match in _UNDO_RE.finditer(command)]


def _event_tokens(entry: dict) -> list[str]:
    """Coarse tokens used to detect A↔B cycles."""
    name = entry.get("name") or entry.get("tool")
    if name != "bash":
        return []
    command = _command(entry)
    if not command.strip():
        return []

    tokens: list[str] = []
    for path in _undo_paths(command):
        tokens.append(f"undo:{path}")
    for path, content_fp in _write_events(command):
        tokens.append(f"write:{path}:{content_fp}")
    if not tokens:
        tokens.append(f"cmd:{_cmd_fingerprint(command)}")
    return tokens


def _is_alternating_pair(seq: list[str], *, min_pairs: int = _MIN_CYCLE_PAIRS) -> bool:
    """True if the suffix is A B A B … with at least min_pairs full cycles."""
    need = 2 * min_pairs
    if len(seq) < need:
        return False
    for length in range(need, len(seq) + 1):
        if length % 2:
            continue
        window = seq[-length:]
        a, b = window[0], window[1]
        if a == b:
            continue
        if all(window[i] == (a if i % 2 == 0 else b) for i in range(length)):
            return True
    return False


def _path_write_undo_oscillating(tokens: list[str], *, min_pairs: int = _MIN_CYCLE_PAIRS) -> bool:
    """write:P:* ↔ undo:P for the same path, twice."""
    by_path: dict[str, list[str]] = {}
    for token in tokens:
        if token.startswith("write:"):
            parts = token.split(":", 2)
            if len(parts) >= 2:
                by_path.setdefault(parts[1], []).append("write")
        elif token.startswith("undo:"):
            path = token.split(":", 1)[1]
            by_path.setdefault(path, []).append("undo")
    for events in by_path.values():
        if _is_alternating_pair(events, min_pairs=min_pairs):
            return True
    return False


def _path_content_ping_pong(tokens: list[str], *, min_pairs: int = _MIN_CYCLE_PAIRS) -> bool:
    """Same path rewritten with alternating content fingerprints."""
    by_path: dict[str, list[str]] = {}
    for token in tokens:
        if not token.startswith("write:"):
            continue
        parts = token.split(":", 2)
        if len(parts) != 3:
            continue
        _kind, path, content_fp = parts
        by_path.setdefault(path, []).append(content_fp)
    for contents in by_path.values():
        if _is_alternating_pair(contents, min_pairs=min_pairs):
            return True
    return False


def oscillation_pattern_reason(
    tool_call_history: list | None,
    *,
    nudge_count: int,
    max_nudges: int,
    window: int = _DEFAULT_WINDOW,
    min_pairs: int = _MIN_CYCLE_PAIRS,
) -> str | None:
    """Return 'oscillating' after tool results when an A↔B cycle is clear."""
    if nudge_count >= max_nudges:
        return None
    history = list(tool_call_history or [])
    if not history:
        return None
    recent = history[-window:]
    tokens: list[str] = []
    for entry in recent:
        tokens.extend(_event_tokens(entry))
    if not tokens:
        return None

    cmd_tokens = [t for t in tokens if t.startswith("cmd:")]
    if _is_alternating_pair(cmd_tokens, min_pairs=min_pairs):
        return "oscillating"
    if _path_write_undo_oscillating(tokens, min_pairs=min_pairs):
        return "oscillating"
    if _path_content_ping_pong(tokens, min_pairs=min_pairs):
        return "oscillating"
    return None


def active_oscillation_reason(
    tool_call_history: list | None,
    *,
    window: int = _DEFAULT_WINDOW,
    min_pairs: int = _MIN_CYCLE_PAIRS,
) -> str | None:
    return oscillation_pattern_reason(
        tool_call_history,
        nudge_count=0,
        max_nudges=1,
        window=window,
        min_pairs=min_pairs,
    )


def proposed_action_while_oscillating_reason(
    tool_calls: list | None,
    tool_call_history: list | None,
    *,
    nudge_count: int,
    max_nudges: int,
) -> str | None:
    """Block a proposed call that would extend an active A↔B cycle."""
    if nudge_count >= max_nudges:
        return None
    if active_oscillation_reason(tool_call_history) is None:
        return None

    history = list(tool_call_history or [])
    hist_tokens: list[str] = []
    for entry in history[-_DEFAULT_WINDOW:]:
        hist_tokens.extend(_event_tokens(entry))
    cmd_hist = [t for t in hist_tokens if t.startswith("cmd:")]
    expected_next: str | None = None
    if len(cmd_hist) >= 2 and _is_alternating_pair(cmd_hist):
        # After ... A B A B, next continuing flip is A.
        expected_next = cmd_hist[-2]

    for call in tool_calls or []:
        if not isinstance(call, dict):
            continue
        entry = {"name": call.get("name"), "args": call.get("args") or {}, "content": {}}
        proposed = _event_tokens(entry)
        if not proposed:
            continue
        # Extending write/undo or content ping-pong: simulate append.
        trial = hist_tokens + proposed
        if _path_write_undo_oscillating(trial) or _path_content_ping_pong(trial):
            # Only block if the proposal itself participates in the cycle.
            if any(t.startswith(("write:", "undo:")) for t in proposed):
                return "oscillating"
        for token in proposed:
            if token.startswith("cmd:") and expected_next and token == expected_next:
                return "oscillating"
            if token.startswith("cmd:") and cmd_hist:
                trial_cmds = cmd_hist + [token]
                if _is_alternating_pair(trial_cmds) and token == cmd_hist[-2 if len(cmd_hist) >= 2 else -1]:
                    return "oscillating"
    return None


def nudge_for_oscillation_reason(reason: str) -> str:
    if reason == "oscillating":
        return OSCILLATING_NUDGE
    return OSCILLATING_NUDGE
