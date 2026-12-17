"""Detect repeated tool failure patterns and escalate strategy mid-run.

Unlike premature-finish gates (which fire when the model tries to stop), this
runs after tool results so the next model turn is pushed off diagnose→retry
death spirals across common blocker classes (disk, apt, permissions, network,
builds, services, git, auth, empty search, path, subagent poll thrash).
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

# --- failure markers (checked in order; first match wins) ---

# Failure classes that are environmental ceilings: nudge once, then hard-stop.
_ENV_CEILING_CLASSES = frozenset({"disk_full", "oom", "quota"})
# Match the default stuck hit threshold so the first clear storm hard-stops
# instead of burning more loops on an unfixable environment.
_ENV_CEILING_HIT_THRESHOLD = 3

_FAILURE_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "disk_full",
        (
            "no space left on device",
            "not enough free space",
            "don't have enough free space",
            "do not have enough free space",
            "enough free space in /var/cache/apt",
            "enospc",
            "no space left",
        ),
    ),
    (
        "oom",
        (
            "cannot allocate memory",
            "out of memory",
            "enomem",
            "killed (oom)",
            "oom-kill",
            "oom killer",
            "std::bad_alloc",
            "java.lang.outofmemoryerror",
            "memoryerror",
        ),
    ),
    (
        "quota",
        (
            "disk quota exceeded",
            "edquot",
            "inode limit",
            "no space left on device (inode",
            "quota exceeded",
            "user quota",
        ),
    ),
    (
        "permission",
        (
            "permission denied",
            "operation not permitted",
            "read-only file system",
            "read-only shell",
            "read-only sub-agent blocked",
            "eacces",
        ),
    ),
    (
        "auth",
        (
            "401 unauthorized",
            "403 forbidden",
            "invalid api key",
            "authentication failed",
            "error code: 401",
            "error code: 403",
            "error code: 429",
            "rate limit",
            "too many requests",
            "spend limit",
        ),
    ),
    (
        "network",
        (
            "could not resolve host",
            "name or service not known",
            "temporary failure in name resolution",
            "connection refused",
            "connection timed out",
            "network is unreachable",
            "failed to connect",
            "curl: (6)",
            "curl: (7)",
            "curl: (28)",
            "http/1.1 404",
            " 404 not found",
            "404:",
        ),
    ),
    (
        "apt_broken",
        (
            "unable to locate package",
            "is not signed",
            "invalid signature was encountered",
            "failed to fetch",
            "you have held broken packages",
            "unable to correct problems",
        ),
    ),
    (
        "git_conflict",
        (
            "conflict (",
            "fix conflicts and then",
            "you have unmerged paths",
            "failed to merge",
            "needs merge",
            "your local changes to the following files would be overwritten",
            "please commit your changes or stash them",
            "not a git repository",
        ),
    ),
    (
        "build_test",
        (
            "error: ",
            "compilation failed",
            "undefined reference",
            "failed building wheel",
            "===== failures =====",
            "failed tests",
            "failures=",
            "error: pytest",
            "make: ***",
            "ninja: build stopped",
            "cargo build failed",
            "javac: command not found",  # often paired with keep retrying compile
        ),
    ),
    (
        "service",
        (
            "connection refused",
            "failed to connect to",
            "no route to host",
            "unit not found",
            "job for ",
            "failed to start",
            "not actively listening",
            "could not connect to server",
        ),
    ),
    (
        "missing_path",
        (
            "no such file or directory",
            "cannot open",
            "not a directory",
            "chdir to cwd",
            "no such file",
        ),
    ),
    (
        "command_missing",
        (
            "command not found",
            "not found in path",
            "no such command",
        ),
    ),
)

_INVENTORY_CMD_RE = re.compile(
    r"^\s*(df|du|mount|find|stat|ls\s+-[lAh]|cat\s+/proc/|du\s|df\s|rg\s|grep\s|locate\s)",
    re.IGNORECASE,
)
_CLEANUP_CMD_RE = re.compile(
    r"\b(apt-get\s+clean|apt-get\s+autoclean|apt-get\s+autoremove|"
    r"rm\s+(-[a-zA-Z]*f|[a-zA-Z]*rf)|truncate\b|docker\s+system\s+prune)\b",
    re.IGNORECASE,
)
_INSTALL_CMD_RE = re.compile(
    r"\b(apt-get\s+install|apt\s+install|apt-get\s+update|apt\s+update)\b",
    re.IGNORECASE,
)
_POLL_CMD_RE = re.compile(
    r"\b(curl\b|wget\b|systemctl\s+(status|is-active)\b|ss\s+-|"
    r"netstat\b|docker\s+ps\b|pgrep\b|ps\s+aux\b)",
    re.IGNORECASE,
)
_BUILD_CMD_RE = re.compile(
    r"\b(pytest|python\s+-m\s+pytest|make\b|mvn\s|gradle\w*|cargo\s+(test|build)|"
    r"npm\s+test|go\s+test|ctest\b|ninja\b)\b",
    re.IGNORECASE,
)
_SEARCH_CMD_RE = re.compile(r"\b(rg\s|grep\s+-r|find\s|git\s+grep|ag\s|ack\s)\b", re.IGNORECASE)

# Map failure class → stuck reason code used in nudges / blocking.
_CLASS_TO_REASON = {
    "disk_full": "stuck_disk",
    "oom": "stuck_oom",
    "quota": "stuck_quota",
    "apt_broken": "stuck_apt",
    "permission": "stuck_permission",
    "network": "stuck_network",
    "auth": "stuck_auth",
    "git_conflict": "stuck_git",
    "build_test": "stuck_build",
    "service": "stuck_service",
    "missing_path": "stuck_path",
    "command_missing": "stuck_command",
    "empty_search": "stuck_search",
    "subagent_poll": "stuck_poll",
    "same_command": "stuck_repeat",
}

STUCK_DISK_NUDGE = (
    "Stop inventory loops. The environment is out of free disk (or apt cannot "
    "write caches). Do one aggressive cleanup now "
    "(`apt-get clean`, wipe `/var/lib/apt/lists/*` and large caches/temps you "
    "do not need), verify `df -h /` shows free space, then retry the install "
    "once—or switch to a non-apt approach. Do not spend the next turns on "
    "`df`/`du`/`find` surveys. If space cannot be freed, state that blocker "
    "with evidence and continue only work that does not need new packages."
)

STUCK_OOM_NUDGE = (
    "The environment is out of memory. Stop launching heavier processes. "
    "Free RAM (kill leftovers, shrink parallelism), retry once with a smaller "
    "footprint, or declare an OOM env ceiling with evidence."
)

STUCK_QUOTA_NUDGE = (
    "A disk/inode quota ceiling was hit. Stop writing more data. Clean quota-"
    "scoped files if allowed, or declare the quota blocker with evidence."
)

STUCK_APT_NUDGE = (
    "Stop repeating the same apt update/install path. The last attempts failed "
    "with the same class of error. Change strategy: clean lists/caches, fix or "
    "bypass the broken index, use packages already on the image, or a minimal "
    "non-apt workaround. Do not re-run the identical apt command."
)

STUCK_PERMISSION_NUDGE = (
    "Stop retrying the same permission-denied path. Change approach: use an "
    "allowed location, adjust ownership/mode if permitted, drop privileges "
    "requirements, or pick a read-only verification path. Do not repeat the "
    "identical failing write/exec."
)

STUCK_NETWORK_NUDGE = (
    "Stop hammering the same network endpoint. The recent calls failed with "
    "DNS/connect/timeout/404-class errors. Change host/URL, check local "
    "service binding, use an alternate source, or proceed with offline evidence. "
    "Do not retry the identical fetch."
)

STUCK_AUTH_NUDGE = (
    "Stop retrying the same auth/rate-limit failure. Fix credentials/scope, "
    "back off, switch route, or continue work that does not need that API. "
    "Do not spam the same failing request."
)

STUCK_GIT_NUDGE = (
    "Stop repeating the same git conflict/dirty-tree command. Resolve or abort "
    "the merge/rebase, stash/commit intentionally, or use a fresh worktree. "
    "Do not re-run the identical failing git operation."
)

STUCK_BUILD_NUDGE = (
    "Stop re-running the same failing build/test unchanged. Isolate one "
    "failing case, read the error, change code or the command materially, then "
    "re-run a narrower check. Do not burn loops on the identical suite."
)

STUCK_SERVICE_NUDGE = (
    "Stop polling a dead service. Inspect config/ports/logs, fix the listener, "
    "or start the correct process—then verify once. Do not busy-wait on curl/"
    "systemctl with no config change."
)

STUCK_PATH_NUDGE = (
    "Stop assuming the same missing path. Locate the real workspace root/"
    "file with a short search, then continue from there. Do not repeat the "
    "identical chdir/open on a path that does not exist."
)

STUCK_COMMAND_NUDGE = (
    "Stop calling a missing binary the same way. Install it if allowed, use a "
    "path that already exists on the image, or substitute another tool. Do not "
    "retry the identical command-not-found."
)

STUCK_SEARCH_NUDGE = (
    "Stop empty-search loops. Recent searches returned nothing useful. Change "
    "the query, search a different tree, or gather evidence another way. Do not "
    "repeat the same find/rg with no new hypothesis."
)

STUCK_POLL_NUDGE = (
    "Stop busy-polling subagents. Do independent work, message with a concrete "
    "ask, or take over yourself if follow-up limits are hit. Do not tight-loop "
    "action=poll."
)

STUCK_REPEAT_NUDGE = (
    "You are repeating the same failing approach. Read the recent tool errors, "
    "change something material (different command, cleanup, alternate tool "
    "path), or report the hard blocker with evidence. Do not retry the same "
    "failing pattern."
)

_NUDGES = {
    "stuck_disk": STUCK_DISK_NUDGE,
    "stuck_oom": STUCK_OOM_NUDGE,
    "stuck_quota": STUCK_QUOTA_NUDGE,
    "stuck_apt": STUCK_APT_NUDGE,
    "stuck_permission": STUCK_PERMISSION_NUDGE,
    "stuck_network": STUCK_NETWORK_NUDGE,
    "stuck_auth": STUCK_AUTH_NUDGE,
    "stuck_git": STUCK_GIT_NUDGE,
    "stuck_build": STUCK_BUILD_NUDGE,
    "stuck_service": STUCK_SERVICE_NUDGE,
    "stuck_path": STUCK_PATH_NUDGE,
    "stuck_command": STUCK_COMMAND_NUDGE,
    "stuck_search": STUCK_SEARCH_NUDGE,
    "stuck_poll": STUCK_POLL_NUDGE,
    "stuck_repeat": STUCK_REPEAT_NUDGE,
}

# Proposed action kinds that should be blocked while a stuck reason is active.
_BLOCK_WHILE_STUCK: dict[str, frozenset[str]] = {
    "stuck_disk": frozenset({"inventory", "install"}),
    "stuck_oom": frozenset({"install", "build", "same_command"}),
    "stuck_quota": frozenset({"inventory", "install", "same_command"}),
    "stuck_apt": frozenset({"install", "inventory"}),
    "stuck_permission": frozenset({"same_command"}),
    "stuck_network": frozenset({"poll", "same_command"}),
    "stuck_auth": frozenset({"same_command"}),
    "stuck_git": frozenset({"same_command"}),
    "stuck_build": frozenset({"build", "same_command"}),
    "stuck_service": frozenset({"poll", "same_command"}),
    "stuck_path": frozenset({"same_command"}),
    "stuck_command": frozenset({"same_command", "install"}),
    "stuck_search": frozenset({"search", "inventory"}),
    "stuck_poll": frozenset({"subagent_poll"}),
    "stuck_repeat": frozenset({"same_command"}),
}

_DEFAULT_WINDOW = 12
_DEFAULT_HIT_THRESHOLD = 3


def _tool_blob(entry: dict) -> str:
    content = entry.get("content")
    parts: list[str] = []
    if isinstance(content, dict):
        for key in ("stdout", "stderr", "error", "instruction", "status"):
            value = content.get(key)
            if isinstance(value, str):
                parts.append(value)
            elif value is not None and key == "status":
                parts.append(str(value))
        for key, value in content.items():
            if isinstance(value, str) and key not in {
                "stdout",
                "stderr",
                "error",
                "instruction",
                "command",
                "status",
            }:
                parts.append(value)
    elif isinstance(content, str):
        parts.append(content)
    return "\n".join(parts).lower()


def _command(entry: dict) -> str:
    args = entry.get("args") or entry.get("arguments") or {}
    if isinstance(args, dict):
        command = args.get("command")
        if isinstance(command, str):
            return command
        # Subagent poll / continue fingerprint.
        action = args.get("action")
        if isinstance(action, str):
            session = args.get("session_id") or ""
            return f"subagent:{action}:{session}"
    return ""


def _command_fingerprint(entry: dict) -> str | None:
    command = _command(entry).strip()
    if not command:
        return None
    # Normalize whitespace so trivial reformats still count as the same command.
    normalized = re.sub(r"\s+", " ", command).strip().lower()
    return hashlib.sha1(normalized.encode()).hexdigest()[:16]


def _exit_code(entry: dict) -> int | None:
    content = entry.get("content")
    if isinstance(content, dict) and "exit_code" in content:
        try:
            return int(content["exit_code"])
        except (TypeError, ValueError):
            return None
    return None


def classify_failure(entry: dict) -> str | None:
    """Return a coarse failure class for one tool history entry, if any."""
    name = entry.get("name") or entry.get("tool")
    blob = _tool_blob(entry)
    args = entry.get("args") or {}

    if name == "subagent":
        action = args.get("action") if isinstance(args, dict) else None
        status = ""
        content = entry.get("content")
        if isinstance(content, dict):
            status = str(content.get("status") or "")
        if action == "poll" and status in {"running", "incomplete"}:
            return "subagent_poll"
        return None

    if name == "bash":
        # Empty search: find/rg with no hits (exit 1 common for rg; empty stdout).
        command = _command(entry)
        if _SEARCH_CMD_RE.search(command):
            code = _exit_code(entry)
            if code not in (None, 0) or (blob.strip() == "" and code == 0 and "find " in command.lower()):
                # rg exit 1 = no matches; find often exit 0 with empty.
                if code == 1 or (code == 0 and not blob.strip()):
                    return "empty_search"
                if "no matches" in blob or "not found" in blob:
                    return "empty_search"

        if not blob:
            return None
        # Local service polls: prefer service over generic network for connect refused.
        if _POLL_CMD_RE.search(command) and any(
            marker in blob
            for marker in (
                "connection refused",
                "failed to connect",
                "failed to start",
                "unit not found",
                "not actively listening",
            )
        ):
            return "service"
        for class_name, markers in _FAILURE_MARKERS:
            if any(marker in blob for marker in markers):
                return class_name
        return None

    # Non-bash tools: still catch auth-ish payloads.
    if blob:
        for class_name, markers in _FAILURE_MARKERS:
            if class_name in {"auth", "network", "permission"} and any(
                marker in blob for marker in markers
            ):
                return class_name
    return None


def classify_command(entry: dict) -> str | None:
    """Return a coarse action kind for blocking same-class retries."""
    name = entry.get("name") or entry.get("tool")
    if name == "subagent":
        args = entry.get("args") or {}
        if isinstance(args, dict) and args.get("action") == "poll":
            return "subagent_poll"
        return None
    if name != "bash":
        return None
    command = _command(entry)
    if not command.strip():
        return None
    if _CLEANUP_CMD_RE.search(command):
        return "cleanup"
    if _INSTALL_CMD_RE.search(command):
        return "install"
    if _BUILD_CMD_RE.search(command):
        return "build"
    if _SEARCH_CMD_RE.search(command):
        return "search"
    if _POLL_CMD_RE.search(command):
        return "poll"
    chunks = [part.strip() for part in re.split(r"[;\n]|&&|\|\|", command) if part.strip()]
    if chunks and all(
        _INVENTORY_CMD_RE.match(chunk)
        or chunk.startswith(("df ", "du ", "find ", "rg ", "grep "))
        or chunk.startswith("mount")
        or "/proc/" in chunk
        for chunk in chunks
    ):
        return "inventory"
    if _INVENTORY_CMD_RE.match(command) or command.lstrip().startswith(("df ", "du ", "find ")):
        return "inventory"
    return None


def _reason_for_class(class_name: str) -> str:
    return _CLASS_TO_REASON.get(class_name, "stuck_repeat")


def stuck_pattern_reason(
    tool_call_history: list | None,
    *,
    nudge_count: int,
    max_nudges: int,
    window: int = _DEFAULT_WINDOW,
    hit_threshold: int = _DEFAULT_HIT_THRESHOLD,
) -> str | None:
    """Return a stuck reason after tool results, or None."""
    if nudge_count >= max_nudges:
        return None
    history = list(tool_call_history or [])
    if not history:
        return None
    recent = history[-window:]
    failures = [classify_failure(entry) for entry in recent]
    commands = [classify_command(entry) for entry in recent]
    counts = Counter(item for item in failures if item)

    disk_hits = counts.get("disk_full", 0)
    apt_hits = counts.get("apt_broken", 0)
    inventory_hits = sum(1 for item in commands if item == "inventory")
    cleanup_hits = sum(1 for item in commands if item == "cleanup")
    install_hits = sum(1 for item in commands if item == "install")

    # Disk pressure + surveying / reinstalling without cleanup.
    if disk_hits >= hit_threshold:
        return "stuck_disk"
    if disk_hits >= 1 and inventory_hits >= hit_threshold and cleanup_hits == 0:
        return "stuck_disk"
    if disk_hits >= 1 and install_hits >= hit_threshold and cleanup_hits == 0:
        return "stuck_disk"
    if apt_hits >= hit_threshold:
        return "stuck_apt"

    # Any single failure class dominating the window.
    for class_name, hits in counts.most_common():
        if hits >= hit_threshold:
            return _reason_for_class(class_name)

    # Identical command fingerprint failing repeatedly.
    fingerprints: list[str] = []
    for entry, failure in zip(recent, failures):
        if failure is None and _exit_code(entry) not in (None, 0):
            failure = "same_command"
        if failure is None:
            continue
        fp = _command_fingerprint(entry)
        if fp:
            fingerprints.append(fp)
    fp_counts = Counter(fingerprints)
    if fp_counts and fp_counts.most_common(1)[0][1] >= hit_threshold:
        return "stuck_repeat"

    return None


def active_stuck_reason(
    tool_call_history: list | None,
    *,
    window: int = _DEFAULT_WINDOW,
    hit_threshold: int = _DEFAULT_HIT_THRESHOLD,
) -> str | None:
    """Stuck reason ignoring nudge budget (for blocking proposed actions)."""
    return stuck_pattern_reason(
        tool_call_history,
        nudge_count=0,
        max_nudges=1,
        window=window,
        hit_threshold=hit_threshold,
    )


def proposed_action_while_stuck_reason(
    tool_calls: list | None,
    tool_call_history: list | None,
    *,
    nudge_count: int,
    max_nudges: int,
) -> str | None:
    """Block another same-class action while a stuck reason is active."""
    if nudge_count >= max_nudges:
        return None
    stuck = active_stuck_reason(tool_call_history)
    if stuck is None:
        return None
    blocked_kinds = _BLOCK_WHILE_STUCK.get(stuck, frozenset())
    if not blocked_kinds:
        return None

    # Fingerprints of recent failing commands for same_command blocking.
    recent_fps: set[str] = set()
    for entry in (tool_call_history or [])[-_DEFAULT_WINDOW:]:
        if classify_failure(entry) or _exit_code(entry) not in (None, 0):
            fp = _command_fingerprint(entry)
            if fp:
                recent_fps.add(fp)

    for call in tool_calls or []:
        if not isinstance(call, dict):
            continue
        entry = {
            "name": call.get("name"),
            "args": call.get("args") or {},
            "content": {},
        }
        kind = classify_command(entry)
        if kind and kind in blocked_kinds:
            return stuck
        if "same_command" in blocked_kinds:
            fp = _command_fingerprint(entry)
            if fp and fp in recent_fps:
                return stuck
    return None


# Back-compat alias used by earlier wiring/tests.
def proposed_inventory_while_stuck_reason(
    tool_calls: list | None,
    tool_call_history: list | None,
    *,
    nudge_count: int,
    max_nudges: int,
) -> str | None:
    return proposed_action_while_stuck_reason(
        tool_calls,
        tool_call_history,
        nudge_count=nudge_count,
        max_nudges=max_nudges,
    )


def nudge_for_stuck_reason(reason: str) -> str:
    return _NUDGES.get(reason, STUCK_REPEAT_NUDGE)


def env_ceiling_exit_reason(
    tool_call_history: list | None,
    *,
    window: int = _DEFAULT_WINDOW,
    hit_threshold: int = _ENV_CEILING_HIT_THRESHOLD,
) -> str | None:
    """Hard-stop when the environment itself is the blocker (disk/OOM/quota).

    Unlike stuck nudges, ceilings are not inventable around: after repeated
    evidence, exit so the run does not burn the remaining loop budget.
    """
    history = list(tool_call_history or [])
    if not history:
        return None
    recent = history[-window:]
    counts = Counter(
        classify_failure(entry) for entry in recent if classify_failure(entry) in _ENV_CEILING_CLASSES
    )
    for class_name, hits in counts.most_common():
        if hits >= hit_threshold:
            return f"EnvCeilingExceeded:{class_name}"
    return None
