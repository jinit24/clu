from __future__ import annotations

from pathlib import Path


MAX_MEMORY_CHARS = 12_000


class MemoryTool:
    """Read and update concise project-specific notes for future agent runs."""

    name = "memory"

    def __init__(self, cwd: str | None):
        self.path = Path(cwd or Path.cwd()).expanduser().resolve() / ".clu" / "MEMORY.md"

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": (
                "Read or update concise, durable project notes for future Clu agents. "
                "Only save stable, useful facts (commands, architecture, user preferences); "
                "never save secrets, credentials, personal data, or unverified assumptions. "
                "Updates replace the whole note; keep it under 12,000 characters."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["read", "write"]},
                    "content": {"type": "string", "description": "Complete concise Markdown memory for action=write."},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        }

    def call(self, args: dict) -> dict:
        action = args.get("action")
        if action == "read":
            try:
                content = self.path.read_text(encoding="utf-8") if self.path.exists() else ""
            except OSError as exc:
                return {"status": "error", "error": f"Could not read memory: {exc}"}
            return {"status": "ok", "path": str(self.path), "content": content}
        if action != "write":
            return {"status": "error", "error": "action must be 'read' or 'write'."}
        content = args.get("content")
        if not isinstance(content, str) or not content.strip():
            return {"status": "error", "error": "Memory content must be a non-empty string."}
        content = content.strip() + "\n"
        if len(content) > MAX_MEMORY_CHARS:
            return {"status": "error", "error": f"Memory exceeds {MAX_MEMORY_CHARS} characters."}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(content, encoding="utf-8")
        except OSError as exc:
            return {"status": "error", "error": f"Could not write memory: {exc}"}
        return {"status": "ok", "path": str(self.path), "characters": len(content)}
