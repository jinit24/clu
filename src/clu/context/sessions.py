"""Small repo-local registry for interactive JSONL conversations."""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from clu.context.jsonl import JsonlContext
from clu.paths import default_session_directory


def session_slug(text: str) -> str:
    """Make a short readable, filesystem-safe name from a task."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words[:6])[:48].strip("-") or "session"


class SessionStore:
    def __init__(self, directory: str | Path | None = None) -> None:
        if directory is None:
            directory = default_session_directory()
        self.directory = Path(directory).expanduser().resolve()

    def create(self, task: str) -> tuple[str, JsonlContext]:
        base = session_slug(task)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = f"{base}-{stamp}"
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        suffix = 1
        while True:
            candidate = name if suffix == 1 else f"{name}-{suffix}"
            path = self.directory / f"{candidate}.jsonl"
            try:
                # Reserve atomically: a competing process must choose another name.
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                suffix += 1
                continue
            os.close(descriptor)
            try:
                return path.stem, JsonlContext(path, resume=True)
            except BaseException:
                path.unlink(missing_ok=True)
                raise

    def open(self, name: str) -> JsonlContext:
        path = self._path(name)
        if not path.is_file():
            raise FileNotFoundError(f"No saved session named {name!r} in {self.directory}")
        return JsonlContext(path, resume=True)

    def list(self) -> list[tuple[str, str]]:
        if not self.directory.exists():
            return []
        sessions = []
        paths = list(self.directory.glob("*.jsonl"))
        def modified(path: Path) -> float:
            try:
                return path.stat().st_mtime
            except OSError:
                return 0
        for path in sorted(paths, key=modified, reverse=True):
            try:
                context = JsonlContext(path, resume=True)
                first = next((str(m.get("content", "")) for m in context.messages() if m.get("role") == "user"), "")
                summary = " ".join(first.split())[:100]
            except (OSError, ValueError):
                summary = "[unreadable session]"
            sessions.append((path.stem, summary))
        return sessions

    def _path(self, name: str) -> Path:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}", name):
            raise ValueError("Session name may contain only letters, numbers, '-' and '_'")
        return self.directory / f"{name}.jsonl"
