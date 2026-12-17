"""Tests for the interchangeable mailbox transport and agent-facing tool."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from clu.agents.mailbox import FileMailbox, MailboxBackend
from clu.tools import MailboxTool


class FileMailboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "mailboxes"
        self.backend = FileMailbox(self.root)
        self.main = MailboxTool(self.backend, "pair-a", "main", "orchestrator")
        self.worker = MailboxTool(self.backend, "pair-a", "worker", "research")

    def tearDown(self):
        self.temp.cleanup()

    def test_schema_requires_all_fields_and_null_defaults_match_tool_behavior(self):
        schema = MailboxTool(self.backend, "schema", "agent", "test").schema
        parameters = schema["parameters"]
        self.assertEqual(set(parameters["required"]), set(parameters["properties"]))
        self.assertTrue(all(
            value.get("anyOf", [{"type": value.get("type")}])[-1]["type"] == "null"
            for key, value in parameters["properties"].items()
            if key != "action"
        ))
        tool = MailboxTool(self.backend, "schema", "agent", "test")
        result = tool.call({
            "action": "receive",
            "recipient": None,
            "content": None,
            "after_id": None,
            "limit": None,
        })
        self.assertEqual(result, {"status": "ok", "messages": []})

    def test_corrupt_participant_json_shapes_are_skipped(self):
        backend = FileMailbox(self.root / "corrupt")
        path = backend._participants_dir("pair-a")
        path.mkdir(parents=True, exist_ok=True)
        import hashlib

        array_name = hashlib.sha256(b"array").hexdigest() + ".json"
        missing_name = hashlib.sha256(b"missing-fields").hexdigest() + ".json"
        (path / array_name).write_text("[]", encoding="utf-8")
        (path / missing_name).write_text(
            '{"mailbox_id":"pair-a"}', encoding="utf-8"
        )
        participants = backend.participants("pair-a")
        self.assertEqual(participants, [])
        with self.assertRaisesRegex(ValueError, "invalid participant record"):
            backend.register("pair-a", "missing-fields", "worker")

    def test_backend_satisfies_protocol_and_tool_is_discoverable(self):
        self.assertIsInstance(self.backend, MailboxBackend)
        self.assertEqual(MailboxTool.name, "mailbox")
        self.assertEqual(MailboxTool(self.backend, "other", "main", "orchestrator").call(
            {"action": "participants"})["participants"][0]["agent_id"], "main")

    def test_direct_messages_both_directions_are_durable_and_file_readable(self):
        out = self.main.call({"action": "send", "recipient": "worker", "content": "inspect contract ✓"})
        self.assertEqual(out["status"], "sent")
        log = next((self.root / self.backend._mailbox_dir("pair-a").name / "messages").glob("*.json"))
        raw = json.loads(log.read_text(encoding="utf-8"))
        self.assertEqual(raw["content"], "inspect contract ✓")
        # New backend instance emulates another process/restart.
        worker = MailboxTool(FileMailbox(self.root), "pair-a", "worker", "research")
        got = worker.call({"action": "receive"})["messages"]
        self.assertEqual(got[0]["id"], out["message"]["id"])
        self.assertEqual(got[0]["content"], "inspect contract ✓")
        worker.call({"action": "send", "recipient": "main", "content": "confirmed"})
        self.assertEqual(self.main.call({"action": "receive"})["messages"][0]["content"], "confirmed")

    def test_receive_without_cursor_uses_last_read_position(self):
        self.main.call({"action": "send", "recipient": "worker", "content": "first"})
        first = self.worker.call({"action": "receive"})["messages"]
        self.assertEqual([message["content"] for message in first], ["first"])

        self.main.call({"action": "send", "recipient": "worker", "content": "second"})
        second = self.worker.call({"action": "receive"})["messages"]
        self.assertEqual([message["content"] for message in second], ["second"])
        self.assertEqual(self.worker.call({"action": "receive"})["messages"], [])

    def test_pair_isolation_broadcast_cursor_and_unknown_recipient(self):
        isolated = MailboxTool(self.backend, "pair-b", "alone", "worker")
        self.main.call({"action": "send", "recipient": "*", "content": "broadcast"})
        self.assertEqual(self.worker.call({"action": "receive"})["messages"][0]["content"], "broadcast")
        self.assertEqual(isolated.call({"action": "receive"})["messages"], [])
        cursor = self.worker.last_received_id
        self.main.call({"action": "send", "recipient": "worker", "content": "next"})
        self.assertEqual(self.worker.call({"action": "receive", "after_id": cursor})["messages"][0]["content"], "next")
        self.assertEqual(self.main.call({"action": "send", "recipient": "absent", "content": "x"})["status"], "error")

    def test_message_cursor_survives_wall_clock_rollback_and_backend_restart(self):
        from unittest.mock import patch

        first_clock = iter((2_000,))
        with patch(
            "clu.agents.mailbox.time.time_ns", side_effect=lambda: next(first_clock)
        ):
            first = self.main.call(
                {"action": "send", "recipient": "worker", "content": "before rollback"}
            )["message"]

        # A fresh backend represents another process/restart. Its persisted
        # sequence must keep IDs monotonic even if the system clock moves back.
        restarted_backend = FileMailbox(self.root)
        restarted_worker = MailboxTool(
            restarted_backend, "pair-a", "worker", "research"
        )
        restarted_sender = MailboxTool(
            restarted_backend, "pair-a", "main", "orchestrator"
        )
        clock = iter((1_000,))
        with patch("clu.agents.mailbox.time.time_ns", side_effect=lambda: next(clock)):
            second = restarted_sender.call(
                {"action": "send", "recipient": "worker", "content": "after rollback"}
            )["message"]

        self.assertGreater(second["id"], first["id"])
        messages = restarted_worker.call(
            {"action": "receive", "after_id": first["id"]}
        )["messages"]
        self.assertEqual([message["content"] for message in messages], ["after rollback"])

    def test_concurrent_publication_cannot_arrive_behind_an_advanced_cursor(self):
        from unittest.mock import patch

        audit_written = threading.Event()
        release_first = threading.Event()
        second_finished = threading.Event()
        results = {}
        errors = []
        original_atomic_json = FileMailbox._atomic_json
        audit_dir = self.backend._messages_dir("pair-a")

        def delay_first_audit(path, data, *, exclusive=False):
            written = original_atomic_json(path, data, exclusive=exclusive)
            if path.parent == audit_dir and data.get("content") == "slow first":
                audit_written.set()
                if not release_first.wait(timeout=5):
                    raise TimeoutError("test did not release the first send")
            return written

        def send_first():
            try:
                results["first"] = self.main.call({
                    "action": "send", "recipient": "worker", "content": "slow first"
                })["message"]
            except Exception as exc:
                errors.append(exc)

        def send_second():
            try:
                results["second"] = self.main.call({
                    "action": "send", "recipient": "worker", "content": "fast second"
                })["message"]
            except Exception as exc:
                errors.append(exc)
            finally:
                second_finished.set()

        with patch.object(FileMailbox, "_atomic_json", new=staticmethod(delay_first_audit)):
            first_thread = threading.Thread(target=send_first)
            second_thread = threading.Thread(target=send_second)
            first_thread.start()
            self.assertTrue(audit_written.wait(timeout=5))
            second_thread.start()
            try:
                # The second writer must wait until the lower cursor is visible
                # in its inbox, not just until its audit record is on disk.
                self.assertFalse(second_finished.wait(timeout=0.2))
            finally:
                release_first.set()
                first_thread.join(timeout=5)
                second_thread.join(timeout=5)

        self.assertEqual(errors, [])
        self.assertFalse(first_thread.is_alive())
        self.assertFalse(second_thread.is_alive())
        first = results["first"]
        second = results["second"]
        self.assertLess(first["id"], second["id"])
        messages = self.worker.call({"action": "receive", "after_id": first["id"]})[
            "messages"
        ]
        self.assertEqual([message["content"] for message in messages], ["fast second"])

    def test_malformed_crash_artifacts_do_not_break_receive(self):
        self.main.call({"action": "send", "recipient": "worker", "content": "valid"})
        directory = self.backend._messages_dir("pair-a")
        (directory / "99999999999999999999.json").write_text("{broken", encoding="utf-8")
        (directory / ".pending-interrupted").write_text("{broken", encoding="utf-8")
        self.assertEqual([m["content"] for m in self.worker.call({"action": "receive"})["messages"]], ["valid"])
        self.assertEqual(self.backend.participants("missing"), [])

    def test_concurrent_writes_produce_unique_ids_and_complete_json(self):
        errors = []
        def send_batch(index):
            try:
                for n in range(12):
                    self.main.call({"action": "send", "recipient": "worker", "content": f"{index}:{n}"})
            except Exception as exc:  # captured to fail assertion in test thread
                errors.append(exc)
        threads = [threading.Thread(target=send_batch, args=(n,)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        messages = self.worker.call({"action": "receive", "limit": 100})["messages"]
        ids = [message["id"] for message in messages]
        self.assertEqual(len(ids), 48)
        self.assertEqual(ids, sorted(set(ids)))

    def test_arguments_and_agent_role_collisions_are_checked(self):
        with self.assertRaises(ValueError):
            MailboxTool(self.backend, "pair-a", "main", "worker")
        for args in (
            {"action": "receive", "after_id": True},
            {"action": "receive", "limit": 101},
            {"action": "send", "recipient": "worker", "content": " "},
            {"action": "unknown"},
        ):
            self.assertEqual(self.main.call(args)["status"], "error")

    def test_default_factory_keeps_mailbox_outside_target_repository(self):
        from unittest.mock import patch
        from clu.run.factory import build_agent

        with tempfile.TemporaryDirectory() as workspace, tempfile.TemporaryDirectory() as home:
            with patch.dict("os.environ", {"CLU_HOME": home}):
                parent = build_agent("demo", "test", workspace, 1.0, 2, schedule_root=None)
            parent_tool = parent.tools["mailbox"]
            self.assertIsInstance(parent_tool, MailboxTool)
            self.assertIsInstance(parent_tool.backend, FileMailbox)
            self.assertEqual(parent_tool.backend.root, (Path(home) / "mailboxes").resolve())
            self.assertFalse(parent_tool.backend.root.is_relative_to(Path(workspace)))
            self.assertIn("subagent", parent.tools)
            result = parent.tools["subagent"].call({"task": "Inspect the contract"})
            child = parent.tools["subagent"]._sessions[result["session_id"]]["agent"]
            child_tool = child.tools["mailbox"]
            self.assertEqual(child_tool.mailbox_id, parent_tool.mailbox_id)
            self.assertEqual(child_tool.agent_id, result["session_id"])
            child_tool.call({
                "action": "send",
                "recipient": parent_tool.agent_id,
                "content": "found evidence",
            })
            self.assertEqual(
                parent_tool.call({"action": "receive"})["messages"][0]["content"],
                "found evidence",
            )


if __name__ == "__main__":
    unittest.main()
