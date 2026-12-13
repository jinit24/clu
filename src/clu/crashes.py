"""Local record of tool crashes the agent should repair on a later run."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path


_LESSON_HEADER = (
    "A previous tool call crashed this session. "
    "Repair the cause and do not repeat the command."
)


def crashes_path() -> Path:
    directory = os.environ.get("CLU_CRASHES_DIR")
    root = Path(directory).expanduser() if directory else Path.home() / ".clu" / "crashes"
    return root / "events.jsonl"


def record_crash(
    *,
    tool: str,
    command: str | None,
    error: str,
    traceback: str,
    cwd: str | None,
    session: str | None,
) -> dict:
    event = {
        "op": "crash",
        "id": uuid.uuid4().hex[:8],
        "t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tool": tool,
        "command": command,
        "error": error,
        "traceback": traceback[-4000:],
        "cwd": cwd,
        "session": session,
    }
    _append(event)
    return event


def mark_read(crash_id: str) -> None:
    _append({"op": "read", "id": crash_id})


def latest_unread(cwd: str | None) -> dict | None:
    wanted = _norm(cwd) if cwd else None
    events = _load()
    read = {event["id"] for event in events if event.get("op") == "read" and isinstance(event.get("id"), str)}
    found = None
    for event in events:
        if event.get("op") != "crash" or event.get("id") in read:
            continue
        if wanted is not None and _norm(event.get("cwd")) != wanted:
            continue
        found = event
    return found


def format_lesson(event: dict) -> str:
    lines = [_LESSON_HEADER, f"tool: {event.get('tool', '')}"]
    command = event.get("command")
    if isinstance(command, str) and command:
        lines.append(f"command: {command}")
    lines.append(f"error: {event.get('error', '')}")
    return "\n".join(lines)


def _append(event: dict) -> None:
    try:
        path = crashes_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, default=str) + "\n")
    except OSError:
        return


def _load() -> list[dict]:
    path = crashes_path()
    if not path.exists():
        return []
    events = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _norm(path) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    try:
        return str(Path(path).expanduser().resolve())
    except OSError:
        return path
