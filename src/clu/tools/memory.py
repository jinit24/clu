from __future__ import annotations

import os
from pathlib import Path


MAX_MEMORY_CHARS = 12_000


class MemoryTool:
    """Read and update durable workspace and local-user memory for future runs."""

    name = "memory"

    def __init__(self, cwd: str | None):
        self.path = Path(cwd or Path.cwd()).expanduser().resolve() / ".clu" / "MEMORY.md"
        clu_home = Path(os.environ.get("CLU_HOME") or (Path.home() / ".clu")).expanduser()
        self.user_path = clu_home.resolve() / "user-memory.md"

    def _path_for_scope(self, scope: str) -> Path | None:
        if scope == "workspace":
            return self.path
        if scope == "user":
            return self.user_path
        return None

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": (
                "Read, update, or clear durable memory for this workspace or the local user across workspaces. "
                "Use scope='workspace' for project facts and scope='user' for durable, non-sensitive user context/preferences. "
                "Never save secrets, credentials, sensitive personal data, or unverified assumptions. "
                "Updates replace the whole note; keep it under 12,000 characters."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["read", "write", "clear"]},
                    "scope": {"type": "string", "enum": ["workspace", "user"], "description": "workspace is shared only by runs in this project; user is shared across workspaces on this machine."},
                    "content": {"type": "string", "description": "Complete concise Markdown memory for action=write."},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        }

    def call(self, args: dict) -> dict:
        action = args.get("action")
        scope = args.get("scope", "workspace")
        path = self._path_for_scope(scope) if isinstance(scope, str) else None
        if path is None:
            return {"status": "error", "error": "scope must be 'workspace' or 'user'."}
        if action == "read":
            try:
                content = path.read_text(encoding="utf-8") if path.exists() else ""
            except OSError as exc:
                return {"status": "error", "error": f"Could not read memory: {exc}"}
            return {"status": "ok", "scope": scope, "path": str(path), "content": content}
        if action == "clear":
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                return {"status": "error", "error": f"Could not clear memory: {exc}"}
            return {"status": "ok", "scope": scope, "path": str(path)}
        if action != "write":
            return {"status": "error", "error": "action must be 'read', 'write', or 'clear'."}
        content = args.get("content")
        if not isinstance(content, str) or not content.strip():
            return {"status": "error", "error": "Memory content must be a non-empty string."}
        content = content.strip() + "\n"
        if len(content) > MAX_MEMORY_CHARS:
            return {"status": "error", "error": f"Memory exceeds {MAX_MEMORY_CHARS} characters."}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        except OSError as exc:
            return {"status": "error", "error": f"Could not write memory: {exc}"}
        return {"status": "ok", "scope": scope, "path": str(path), "characters": len(content)}
