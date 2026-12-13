from __future__ import annotations

import json
import os
from pathlib import Path


class JsonlContext:
    """Append conversation messages to a JSONL file and optionally resume them."""

    def __init__(self, path: str | os.PathLike, resume: bool = False) -> None:
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._messages: list[dict] = []
        if resume:
            self._load()
        else:
            self.path.write_text("", encoding="utf-8")

    def messages(self) -> list[dict]:
        return self._messages

    def clear(self) -> None:
        self._messages.clear()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        lines = data.splitlines(keepends=True)
        for index, line in enumerate(lines):
            try:
                message = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                if index == len(lines) - 1 and not line.endswith(b"\n"):
                    with self.path.open("r+b") as stream:
                        stream.truncate(len(data) - len(line))
                    break
                raise ValueError(f"Invalid JSONL session message at {self.path}:{index + 1}")
            if not isinstance(message, dict):
                raise ValueError(f"Session entry at {self.path}:{index + 1} is not a message object")
            self._messages.append(message)

    def add(self, *messages: dict) -> None:
        if not messages:
            return
        # The session directory can disappear while the process is running,
        # for example when a tool deletes `.clu`. Recreate it and, if the
        # transcript file is gone, write the in-memory history back.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        missing = not self.path.exists()
        payload = [*self._messages, *messages] if missing else messages
        lines = "".join(json.dumps(message, ensure_ascii=False, default=str) + "\n" for message in payload)
        with self.path.open("w" if missing else "a", encoding="utf-8") as stream:
            stream.write(lines)
            stream.flush()
            os.fsync(stream.fileno())
        self._messages.extend(messages)

    def messages(self) -> list[dict]:
        return self._messages

    def clear(self) -> None:
        self._messages.clear()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")
