"""Agent-facing mailbox tool; the backend interface lives in clu.agents.mailbox."""
from __future__ import annotations

from clu.agents.mailbox import MailboxBackend


class MailboxTool:
    """Agent-facing tool to discover peers and exchange durable messages."""

    name = "mailbox"

    def __init__(
        self,
        backend: MailboxBackend,
        mailbox_id: str,
        agent_id: str,
        role: str,
    ) -> None:
        """Bind this tool to one registered agent in a shared mailbox."""
        if not all(
            isinstance(value, str) and value.strip()
            for value in (mailbox_id, agent_id, role)
        ):
            raise ValueError("mailbox_id, agent_id, and role must be non-empty strings")
        self.backend = backend
        self.mailbox_id = mailbox_id
        self.agent_id = agent_id
        self.role = role
        self.last_received_id = 0
        backend.register(mailbox_id, agent_id, role)

    @property
    def schema(self) -> dict[str, object]:
        """Return the function schema accepted by the shared tool interface."""
        return {
            "type": "function",
            "name": self.name,
            "description": (
                f"Communicate with agents in shared mailbox {self.mailbox_id!r}. "
                f"Your agent ID is {self.agent_id!r}. Use participants to discover peers; "
                "send to an agent ID or '*' to broadcast; receive using after_id as the cursor. "
                "Messages persist between agent turns."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["participants", "send", "receive"],
                    },
                    "recipient": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "description": "Agent ID or '*' for broadcast; only used when sending.",
                    },
                    "content": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "description": "Message body; only used when sending.",
                    },
                    "thread_id": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "description": "Optional conversation ID for grouping related messages.",
                    },
                    "reply_to": {
                        "anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}],
                        "description": "Optional ID of the message being answered.",
                    },
                    "after_id": {
                        "anyOf": [
                            {"type": "integer", "minimum": 0},
                            {"type": "null"},
                        ],
                        "description": "Exclusive receive cursor; omitted means after this agent's last mailbox read (or zero initially).",
                    },
                    "limit": {
                        "anyOf": [
                            {"type": "integer", "minimum": 1, "maximum": 100},
                            {"type": "null"},
                        ],
                        "description": "Maximum received messages; defaults to 50.",
                    },
                },
                "required": [
                    "action",
                    "recipient",
                    "content",
                    "thread_id",
                    "reply_to",
                    "after_id",
                    "limit",
                ],
                "additionalProperties": False,
            },
        }

    def call(self, args: dict[str, object]) -> dict[str, object]:
        """Run the selected mailbox action and return a structured result."""
        action = args.get("action")
        if action == "participants":
            return {
                "status": "ok",
                "mailbox_id": self.mailbox_id,
                "agent_id": self.agent_id,
                "participants": self.backend.participants(self.mailbox_id),
            }
        if action == "send":
            recipient, content = args.get("recipient"), args.get("content")
            if not isinstance(recipient, str) or not recipient.strip():
                return {
                    "status": "error",
                    "error": "recipient must be a non-empty agent ID or '*'",
                }
            if not isinstance(content, str) or not content.strip():
                return {
                    "status": "error",
                    "error": "content must be a non-empty string",
                }
            if len(content) > 20_000:
                return {
                    "status": "error",
                    "error": "content exceeds 20000 characters",
                }
            thread_id = args.get("thread_id")
            if thread_id is not None and (
                not isinstance(thread_id, str) or not thread_id.strip()
            ):
                return {"status": "error", "error": "thread_id must be a non-empty string or null"}
            reply_to = args.get("reply_to")
            if reply_to is not None and (
                not isinstance(reply_to, int) or isinstance(reply_to, bool) or reply_to < 1
            ):
                return {"status": "error", "error": "reply_to must be a positive integer or null"}
            try:
                message = self.backend.send(
                    self.mailbox_id,
                    self.agent_id,
                    recipient,
                    content.strip(),
                    thread_id.strip() if thread_id is not None else None,
                    reply_to,
                )
            except ValueError as error:
                return {"status": "error", "error": str(error)}
            return {"status": "sent", "message": message}
        if action == "receive":
            # Omitted/None cursors resume from this tool instance's last successful
            # read. An explicit after_id remains an intentional replay/seek.
            after_id = args.get("after_id")
            if after_id is None:
                after_id = self.last_received_id
            limit = args.get("limit", 50)
            if limit is None:
                limit = 50
            if (
                not isinstance(after_id, int)
                or isinstance(after_id, bool)
                or after_id < 0
            ):
                return {
                    "status": "error",
                    "error": "after_id must be a non-negative integer",
                }
            if (
                not isinstance(limit, int)
                or isinstance(limit, bool)
                or not 1 <= limit <= 100
            ):
                return {
                    "status": "error",
                    "error": "limit must be an integer from 1 to 100",
                }
            try:
                messages = self.backend.receive(
                    self.mailbox_id,
                    self.agent_id,
                    after_id,
                    limit,
                )
            except ValueError as error:
                return {"status": "error", "error": str(error)}
            if messages:
                self.last_received_id = max(
                    self.last_received_id,
                    max(message["id"] for message in messages),
                )
            return {"status": "ok", "messages": messages}
        return {
            "status": "error",
            "error": "action must be participants, send, or receive",
        }
