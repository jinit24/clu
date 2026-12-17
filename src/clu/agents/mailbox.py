"""Swappable message transport for agents sharing an orchestration mailbox.

The backend is deliberately synchronous and transport-neutral. The default
file-based JSON implementation keeps message logs human-inspectable and durable.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Protocol, TypedDict, runtime_checkable


class Participant(TypedDict):
    """Public participant information returned by a mailbox."""

    agent_id: str
    role: str
    joined_at: float


class Message(TypedDict):
    """Stored mailbox message and its stable receive cursor."""

    mailbox_id: str
    id: int
    sender: str
    recipient: str
    content: str
    created_at: float
    thread_id: str | None
    reply_to: int | None


@runtime_checkable
class MailboxBackend(Protocol):
    """Transport contract used by agent mailbox tools."""

    def register(self, mailbox_id: str, agent_id: str, role: str) -> None:
        """Register an agent; repeating the same registration is idempotent."""
        ...

    def participants(self, mailbox_id: str) -> list[Participant]:
        """Return participants in stable join order; unknown mailboxes are empty."""
        ...

    def send(
        self,
        mailbox_id: str,
        sender: str,
        recipient: str,
        content: str,
        thread_id: str | None = None,
        reply_to: int | None = None,
    ) -> Message:
        """Persist a message with optional conversation/reply correlation."""
        ...

    def receive(
        self, mailbox_id: str, recipient: str, after_id: int = 0, limit: int = 50
    ) -> list[Message]:
        """Return visible messages after a cursor in ascending ID order."""
        ...


class FileMailbox:
    """Human-inspectable local mailbox using atomic JSON files.

    Each recipient has an inbox containing one immutable JSON file per message;
    ``receive`` reads only that inbox. A mailbox-wide ``messages`` directory is
    retained as an audit log and for one-time migration of older mailboxes.
    IDs are monotonic nanosecond-based cursors, allocated under a SQLite write
    lock so clock rollback and concurrent sends cannot reorder publication.
    Exclusive atomic JSON publication prevents partial reads.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    @staticmethod
    def _key(value: str) -> str:
        """Map a public identifier to a filesystem-safe, stable directory name."""
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _mailbox_dir(self, mailbox_id: str) -> Path:
        return self.root / self._key(mailbox_id)

    def _participant_path(self, mailbox_id: str, agent_id: str) -> Path:
        return self._participants_dir(mailbox_id) / f"{self._key(agent_id)}.json"

    def _participants_dir(self, mailbox_id: str) -> Path:
        return self._mailbox_dir(mailbox_id) / "participants"

    def _messages_dir(self, mailbox_id: str) -> Path:
        """Mailbox-wide append-only audit log (also the legacy layout)."""
        return self._mailbox_dir(mailbox_id) / "messages"

    def _inbox_dir(self, mailbox_id: str, agent_id: str) -> Path:
        return self._mailbox_dir(mailbox_id) / "inboxes" / self._key(agent_id)

    def _inbox_messages_dir(self, mailbox_id: str, agent_id: str) -> Path:
        return self._inbox_dir(mailbox_id, agent_id) / "messages"

    def _begin_message_sequence(self, mailbox_id: str) -> sqlite3.Connection:
        """Lock the mailbox sequence until a send is fully published.

        Keeping the transaction open through audit/inbox publication ensures
        that IDs are observed in the same order they become receivable.
        """
        mailbox_dir = self._mailbox_dir(mailbox_id)
        mailbox_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(mailbox_dir / ".sequence.sqlite3", timeout=30)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS message_sequence "
            "(singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
            "last_id INTEGER NOT NULL)"
        )
        row = connection.execute(
            "SELECT last_id FROM message_sequence WHERE singleton = 1"
        ).fetchone()
        if row is None:
            audit_dir = self._messages_dir(mailbox_id)
            existing_ids: list[int] = []
            if audit_dir.exists():
                for path in audit_dir.glob("*.json"):
                    try:
                        existing_ids.append(int(path.stem))
                    except ValueError:
                        continue
            last_id = max(existing_ids, default=0)
            connection.execute(
                "INSERT INTO message_sequence (singleton, last_id) VALUES (1, ?)",
                (last_id,),
            )
        return connection

    @staticmethod
    def _reserve_message_id(
        connection: sqlite3.Connection, minimum_id: int = 0
    ) -> int:
        """Reserve the next cursor inside the caller's write transaction."""
        last_id = connection.execute(
            "SELECT last_id FROM message_sequence WHERE singleton = 1"
        ).fetchone()[0]
        message_id = max(time.time_ns(), last_id + 1, minimum_id)
        connection.execute(
            "UPDATE message_sequence SET last_id = ? WHERE singleton = 1",
            (message_id,),
        )
        return message_id

    def _migrate_legacy_messages(self, mailbox_id: str, recipient: str) -> None:
        """Import messages from the old shared log once for this recipient."""
        inbox = self._inbox_dir(mailbox_id, recipient)
        marker = inbox / ".legacy-imported"
        if marker.exists():
            return
        target = self._inbox_messages_dir(mailbox_id, recipient)
        legacy = self._messages_dir(mailbox_id)
        if legacy.exists():
            # A message may race with the initial scan. Repeatedly scan until two
            # consecutive passes are quiet, then publish the migration marker.
            # New sends also write to inboxes directly, so this is only a bridge
            # for pre-inbox message files.
            for source in legacy.glob("*.json"):
                try:
                    data = json.loads(source.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if (
                    not isinstance(data, dict)
                    or data.get("mailbox_id") != mailbox_id
                    or data.get("recipient") not in (recipient, "*")
                    or not isinstance(data.get("id"), int)
                ):
                    continue
                try:
                    message_id = int(source.stem)
                except ValueError:
                    continue
                if message_id != data["id"]:
                    continue
                # Older shared-log records predate explicit thread metadata.
                data.setdefault("thread_id", None)
                data.setdefault("reply_to", None)
                self._atomic_json(target / source.name, data, exclusive=True)
        # An atomic marker makes the potentially broad legacy scan a one-time
        # cost; subsequent receives enumerate only this agent's inbox.
        self._atomic_json(marker, {"mailbox_id": mailbox_id, "agent_id": recipient})

    @staticmethod
    def _atomic_json(
        path: Path, data: dict[str, object], *, exclusive: bool = False
    ) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, temporary = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            if exclusive:
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    return False
            else:
                os.replace(temporary, path)
            return True
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    def register(self, mailbox_id: str, agent_id: str, role: str) -> None:
        """Add a participant without resetting an identical existing record."""
        path = self._participant_path(mailbox_id, agent_id)
        record = {
            "mailbox_id": mailbox_id,
            "agent_id": agent_id,
            "role": role,
            "joined_at": time.time(),
        }
        if self._atomic_json(path, record, exclusive=True):
            return
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            existing_mailbox = existing["mailbox_id"]
            existing_agent = existing["agent_id"]
            existing_role = existing["role"]
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            raise ValueError(
                f"invalid participant record for agent {agent_id!r}"
            ) from None
        if existing_mailbox != mailbox_id or existing_agent != agent_id:
            raise ValueError("participant identity hash collision")
        if existing_role != role:
            raise ValueError(
                f"agent ID {agent_id!r} already registered with role {existing_role!r}"
            )

    def participants(self, mailbox_id: str) -> list[Participant]:
        """List valid participant records, skipping corrupt artifacts."""
        result: list[Participant] = []
        directory = self._participants_dir(mailbox_id)
        if not directory.exists():
            return result
        for path in directory.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue  # Ignore incomplete/corrupt artifacts; valid writes are atomic.
            if not isinstance(data, dict) or data.get("mailbox_id") != mailbox_id:
                continue
            try:
                agent_id = data["agent_id"]
                role = data["role"]
                joined_at = data["joined_at"]
            except KeyError:
                continue
            if (
                isinstance(agent_id, str)
                and isinstance(role, str)
                and isinstance(joined_at, (int, float))
                and not isinstance(joined_at, bool)
            ):
                result.append(
                    {"agent_id": agent_id, "role": role, "joined_at": joined_at}
                )
        return sorted(
            result, key=lambda item: (item["joined_at"], item["agent_id"])
        )

    def send(
        self,
        mailbox_id: str,
        sender: str,
        recipient: str,
        content: str,
        thread_id: str | None = None,
        reply_to: int | None = None,
    ) -> Message:
        """Persist a direct/broadcast message and route a copy to each inbox."""
        sender_path = self._participant_path(mailbox_id, sender)
        if not sender_path.exists():
            raise ValueError(f"unknown sender in mailbox: {sender}")
        if (
            recipient != "*"
            and not self._participant_path(mailbox_id, recipient).exists()
        ):
            raise ValueError(f"unknown recipient in mailbox: {recipient}")
        audit_dir = self._messages_dir(mailbox_id)
        audit_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        recipients = (
            [participant["agent_id"] for participant in self.participants(mailbox_id)]
            if recipient == "*"
            else [recipient]
        )
        sequence = self._begin_message_sequence(mailbox_id)
        audit_path: Path | None = None
        audit_published = False
        published: list[Path] = []
        try:
            record: Message = {
                "mailbox_id": mailbox_id,
                "id": self._reserve_message_id(sequence),
                "sender": sender,
                "recipient": recipient,
                "content": content,
                "created_at": time.time(),
                "thread_id": thread_id,
                "reply_to": reply_to,
            }
            while True:
                audit_path = audit_dir / f"{record['id']:020d}.json"
                if self._atomic_json(audit_path, record, exclusive=True):
                    audit_published = True
                    break
                # A legacy writer may have published this timestamp without
                # updating the sequence table. Move past it while still holding
                # the process-shared transaction lock.
                record["id"] = self._reserve_message_id(sequence, record["id"] + 1)
                record["created_at"] = time.time()

            for agent_id in recipients:
                inbox_path = (
                    self._inbox_messages_dir(mailbox_id, agent_id)
                    / f"{record['id']:020d}.json"
                )
                if not self._atomic_json(inbox_path, record, exclusive=True):
                    raise FileExistsError(f"duplicate inbox message ID {record['id']}")
                published.append(inbox_path)
            # Commit only after every inbox has the message. A later sender can
            # then only publish a larger cursor after this one is receivable.
            sequence.commit()
            return record
        except Exception:
            # Roll back ordinary write failures. The audit copy remains the
            # durable record of attempted delivery if a process crashes mid-send.
            for path in published:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            if audit_published and audit_path is not None:
                try:
                    audit_path.unlink()
                except FileNotFoundError:
                    pass
            raise
        finally:
            sequence.close()

    def receive(
        self, mailbox_id: str, recipient: str, after_id: int = 0, limit: int = 50
    ) -> list[Message]:
        """Read up to ``limit`` direct/broadcast messages after ``after_id``."""
        if not self._participant_path(mailbox_id, recipient).exists():
            raise ValueError(f"unknown recipient in mailbox: {recipient}")
        self._migrate_legacy_messages(mailbox_id, recipient)
        messages: list[Message] = []
        directory = self._inbox_messages_dir(mailbox_id, recipient)
        if not directory.exists():
            return messages
        for path in directory.glob("*.json"):
            try:
                message_id = int(path.stem)
            except ValueError:
                continue
            if message_id <= after_id:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if (
                isinstance(data, dict)
                and data.get("mailbox_id") == mailbox_id
                and data.get("recipient") in (recipient, "*")
                and isinstance(data.get("id"), int)
            ):
                messages.append(data)
        messages.sort(key=lambda message: message["id"])
        return messages[:limit]

