import unittest
from unittest.mock import Mock

from clu.agents.base_agent import BaseAgent
from clu.agents.subagent import SubagentTool
from clu.tools.bash import BashTool
from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT
from clu.run.factory import build_agent


class SubagentBudgetTests(unittest.TestCase):
    def test_explicit_worker_budget_overrides_short_default(self):
        for requested, expected in ((None, 5), (24, 24)):
            with self.subTest(requested=requested):
                parent = build_agent(
                    model_provider="demo", model="demo", cwd=None,
                    max_cost=1.0, max_loops=40, schedule_root=None,
                    enable_web=False, subagent_max_loops=requested,
                )
                child = parent.tool_registry.get("subagent").agent_factory()
                self.assertEqual(parent.max_loop_count, 40)
                self.assertEqual(child.max_loop_count, expected)

    def test_worker_budget_must_be_positive(self):
        with self.assertRaisesRegex(ValueError, "subagent_max_loops must be positive"):
            build_agent(
                model_provider="demo", model="demo", cwd=None,
                max_cost=1.0, max_loops=40, subagent_max_loops=0,
            )


class SubagentToolTests(unittest.TestCase):
    def test_large_result_preserves_whether_worker_completed(self):
        for role, status in (("assistant", "completed"), ("exit", "incomplete")):
            with self.subTest(role=role):
                child = Mock()
                child.run.return_value = {"role": role, "content": "finding " * 1000}
                child.cost_usd = 0.02
                child.loop_count = 6
                tool = SubagentTool(lambda: child, max_result_chars=1024)

                result = tool.call({"task": "audit parser behavior"})

                self.assertEqual(result["status"], status)
                self.assertTrue(result["result_truncated"])
                self.assertEqual(result["result"]["role"], role)
                self.assertTrue(result["result"]["content"].startswith("finding "))
                self.assertLess(len(result["result"]["content"]), 1024)
                self.assertEqual(result["cost_usd"], 0.02)

    def test_child_receives_task_and_returns_accounted_bounded_result(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "found src/a.py:10"}
        child.cost_usd = 0.02
        child.loop_count = 2
        factory = Mock(return_value=child)
        tool = SubagentTool(factory, max_children=1)

        result = tool.call({"task": "find the parser"})

        factory.assert_called_once()
        self.assertEqual(len(factory.call_args.args), 1)
        child.run.assert_called_once_with("find the parser")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["cost_usd"], 0.02)
        self.assertIn("src/a.py", result["result"]["content"])
        self.assertEqual(tool.call({"task": "another"})["status"], "limit_reached")

    def test_parent_can_challenge_same_child_with_retained_context(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "likely bug"}
        child.continue_run.return_value = {"role": "assistant", "content": "reproduced at src/a.py:8"}
        child.cost_usd = 0.02
        child.loop_count = 1
        tool = SubagentTool(lambda: child)

        first = tool.call({"task": "investigate"})
        second = tool.call({"session_id": first["session_id"], "task": "show a minimal reproduction"})

        child.run.assert_called_once_with("investigate")
        child.continue_run.assert_called_once_with("show a minimal reproduction", max_steps=3)
        self.assertEqual(second["result"]["content"], "reproduced at src/a.py:8")
        self.assertEqual(second["followups_remaining"], 1)
        self.assertEqual(tool.calls, 1)

    def test_followup_round_and_step_limits_are_enforced(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "first"}
        child.continue_run.return_value = {"role": "assistant", "content": "followup"}
        child.cost_usd = 0.0
        child.loop_count = 1
        tool = SubagentTool(lambda: child, max_followup_rounds=1, max_followup_steps=2)
        first = tool.call({"task": "inspect"})
        session_id = first["session_id"]

        self.assertEqual(tool.call({"session_id": session_id, "task": "verify"})["status"], "completed")
        limited = tool.call({"session_id": session_id, "task": "verify again"})
        self.assertEqual(limited["status"], "followup_limit_reached")
        child.continue_run.assert_called_once_with("verify", max_steps=2)

    def test_unknown_session_does_not_create_a_child(self):
        factory = Mock()
        tool = SubagentTool(factory)
        result = tool.call({"session_id": "not-real", "task": "verify"})
        self.assertEqual(result["status"], "error")
        factory.assert_not_called()

    def test_followup_cost_is_incremental_and_total_budget_stops_more_calls(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "first"}
        child.continue_run.side_effect = lambda *a, **k: (
            setattr(child, "cost_usd", 0.03) or {"role": "assistant", "content": "checked"}
        )
        child.cost_usd = 0.02
        child.max_cost_usd = 0.05
        child.loop_count = 1
        tool = SubagentTool(lambda: child, max_child_cost_usd=0.05, max_total_cost_usd=0.05)
        first = tool.call({"task": "inspect"})
        follow = tool.call({"session_id": first["session_id"], "task": "verify"})
        self.assertAlmostEqual(first["cost_usd"], 0.02)
        self.assertAlmostEqual(follow["cost_usd"], 0.01)
        self.assertAlmostEqual(tool.total_cost_usd, 0.03)
        child.continue_run.assert_called_once()

    def test_zero_followup_rounds_disables_followups(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "done"}
        child.cost_usd = 0.0
        tool = SubagentTool(lambda: child, max_followup_rounds=0)
        first = tool.call({"task": "inspect"})
        self.assertEqual(tool.call({"session_id": first["session_id"], "task": "check"})["status"], "followup_limit_reached")
        child.continue_run.assert_not_called()

    def test_child_limit_is_unbounded_by_default(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "done"}
        child.cost_usd = 0.0
        child.loop_count = 1
        tool = SubagentTool(lambda: child)

        for _ in range(51):
            result = tool.call({"task": "inspect an independent module"})
            self.assertEqual(result["status"], "completed")

        self.assertEqual(tool.calls, 51)

    def test_child_limit_can_be_configured_explicitly(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "done"}
        child.cost_usd = 0.0
        child.loop_count = 1
        tool = SubagentTool(lambda: child, max_children=2)

        self.assertEqual(tool.call({"task": "first"})["status"], "completed")
        self.assertEqual(tool.call({"task": "second"})["status"], "completed")
        self.assertEqual(tool.call({"task": "third"})["status"], "limit_reached")
        self.assertEqual(tool.calls, 2)

    def test_parent_accounts_for_child_cost(self):
        model = Mock()
        model.call.return_value = {"role": "assistant", "content": "ok", "extra": {"cost_usd": 0.1}}
        tool = Mock()
        tool.name = "subagent"
        tool.schema = {"type": "function", "name": "subagent"}
        tool.call.return_value = {"status": "completed", "cost_usd": 0.2}
        agent = BaseAgent(model=model, tools=[tool])
        agent.execute_tool_calls({"tool_calls": [{"name": "subagent", "args": {}}]})
        self.assertEqual(agent.cost_usd, 0.2)

    def test_invalid_and_oversized_task_rejected(self):
        tool = SubagentTool(Mock(), max_task_chars=4)
        self.assertEqual(tool.call({"task": " "})["status"], "error")
        self.assertEqual(tool.call({"task": "12345"})["status"], "error")

    def test_child_exception_is_reported(self):
        child = Mock()
        child.run.side_effect = RuntimeError("failed")
        result = SubagentTool(lambda: child).call({"task": "research"})
        self.assertEqual(result["status"], "error")
        self.assertIn("RuntimeError", result["error"])


class ReadOnlyBashTests(unittest.TestCase):
    def test_blocks_common_mutating_shell_commands(self):
        tool = BashTool(read_only=True)
        for command in ("touch marker", "echo hi > marker", "git reset --hard"):
            with self.subTest(command=command):
                result = tool.call({"command": command})
                self.assertEqual(result["exit_code"], 1)
                self.assertIn("Read-only", result["stderr"])

    def test_allows_read_only_inspection(self):
        result = BashTool(read_only=True).call({"command": "printf hi"})
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["stdout"], "hi")


if __name__ == "__main__":
    unittest.main()

class DirectorPromptTests(unittest.TestCase):
    def test_worker_prompt_has_proportionate_evidence_guidance(self):
        for phrase in (
            "Back material factual claims with evidence",
            "Prefer primary sources",
            "Separate fact from inference",
            "never invent evidence, citations, or validation",
            "do not add irrelevant research or citations",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, SUBAGENT_SYSTEM_PROMPT)

    def test_worker_prompt_requires_scope_evidence_oracle_and_handoff(self):
        from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT

        for phrase in (
            "Treat the delegated task as your contract",
            "edit permissions/ownership",
            "acceptance criteria",
            "silently widen",
            "conflicts, dependencies",
            "collection/runtime failures",
            "expected behavior and its source/strength",
            "smallest reproducible case",
            "exact scope and files examined/changed",
            "shared\nbaseline, conflict resolution",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, SUBAGENT_SYSTEM_PROMPT)

    def test_factory_uses_base_prompt_for_director_and_worker_prompt_for_child(self):
        import tempfile
        from pathlib import Path
        from clu.prompts import BASE_AGENT_SYSTEM_PROMPT
        from clu.run.factory import build_agent
        with tempfile.TemporaryDirectory() as directory:
            director = build_agent("demo", "test", str(Path(directory)), 1.0, 2, schedule_root=None)
            child = director.tools["subagent"].agent_factory()
            self.assertIn(BASE_AGENT_SYSTEM_PROMPT, director.system_prompt)
            self.assertIn("share a durable mailbox", director.system_prompt)
            self.assertIn("shared mailbox", director.tools["mailbox"].schema["description"])
            self.assertIn("bounded Clu worker", child.system_prompt)
            self.assertIn("Treat worker reports as leads", director.system_prompt)

class MailboxTests(unittest.TestCase):
    def test_agents_discover_message_and_persist_across_backend_restart(self):
        import tempfile
        from pathlib import Path
        from clu.agents.mailbox import FileMailbox
        from clu.tools import MailboxTool

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mailboxes"
            backend = FileMailbox(path)
            parent = MailboxTool(backend, "pair-1", "main", "orchestrator")
            worker = MailboxTool(backend, "pair-1", "worker-1", "research")
            self.assertEqual({p["agent_id"] for p in worker.call({"action": "participants"})["participants"]}, {"main", "worker-1"})
            sent = parent.call({"action": "send", "recipient": "worker-1", "content": "Check the contract source."})
            self.assertEqual(sent["status"], "sent")
            # Re-open from disk to verify this is not merely in-process state.
            worker_after_restart = MailboxTool(FileMailbox(path), "pair-1", "worker-1", "research")
            received = worker_after_restart.call({"action": "receive"})
            self.assertEqual(received["messages"][0]["content"], "Check the contract source.")
            self.assertEqual(received["messages"][0]["id"], sent["message"]["id"])
            worker_after_restart.call({"action": "send", "recipient": "main", "content": "Verified."})
            self.assertEqual(parent.call({"action": "receive"})["messages"][0]["content"], "Verified.")

    def test_mailbox_isolates_pairs_rejects_unknown_peers_and_validates_arguments(self):
        import tempfile
        from pathlib import Path
        from clu.agents.mailbox import FileMailbox
        from clu.tools import MailboxTool

        with tempfile.TemporaryDirectory() as directory:
            backend = FileMailbox(Path(directory) / "mailboxes")
            sender = MailboxTool(backend, "pair-a", "a", "main")
            MailboxTool(backend, "pair-b", "b", "worker")
            self.assertEqual(sender.call({"action": "send", "recipient": "b", "content": "no"})["status"], "error")
            self.assertEqual(sender.call({"action": "send", "recipient": "missing", "content": "no"})["status"], "error")
            self.assertEqual(sender.call({"action": "receive", "after_id": True})["status"], "error")
            self.assertEqual(sender.call({"action": "receive", "limit": 101})["status"], "error")
            self.assertEqual(sender.call({"action": "unknown"})["status"], "error")

    def test_factory_gives_parent_and_child_same_mailbox(self):
        import tempfile
        from clu.agents.mailbox import FileMailbox
        from pathlib import Path
        from clu.run.factory import build_agent

        with tempfile.TemporaryDirectory() as directory:
            agent = build_agent("demo", "test", directory, 1.0, 2, schedule_root=None, mailbox_backend=FileMailbox(Path(directory) / "factory-mailboxes"))
            mailbox_tool = agent.tools["mailbox"]
            self.assertEqual(mailbox_tool.call({"action": "participants"})["participants"][0]["role"], "orchestrator")
            subagent = agent.tools["subagent"]
            # The child mailbox tool is attached at invocation time after a unique session ID is assigned.
            result = subagent.call({"task": "inspect"})
            child = subagent._sessions[result["session_id"]]["agent"]
            child_mailbox = child.tools["mailbox"]
            self.assertEqual(child_mailbox.mailbox_id, mailbox_tool.mailbox_id)
            self.assertEqual(child_mailbox.agent_id, result["session_id"])
            child_mailbox.call({"action": "send", "recipient": mailbox_tool.agent_id, "content": "child to parent"})
            self.assertEqual(mailbox_tool.call({"action": "receive"})["messages"][0]["content"], "child to parent")
            mailbox_tool.call({"action": "send", "recipient": result["session_id"], "content": "parent to child"})
            self.assertEqual(child_mailbox.call({"action": "receive"})["messages"][0]["content"], "parent to child")

    def test_concurrent_sends_have_unique_ordered_ids_and_private_inboxes(self):
        import tempfile
        import threading
        from pathlib import Path
        from clu.agents.mailbox import FileMailbox
        from clu.tools import MailboxTool

        with tempfile.TemporaryDirectory() as directory:
            backend = FileMailbox(Path(directory) / "mailboxes")
            main = MailboxTool(backend, "pair", "main", "orchestrator")
            left = MailboxTool(backend, "pair", "left", "research")
            right = MailboxTool(backend, "pair", "right", "test")
            errors = []
            def send_many(tool, peer):
                try:
                    for n in range(20):
                        tool.call({"action": "send", "recipient": peer, "content": f"{tool.agent_id}-{n}"})
                except Exception as error:
                    errors.append(error)
            threads = [threading.Thread(target=send_many, args=(left, "main")),
                       threading.Thread(target=send_many, args=(right, "main")),
                       threading.Thread(target=send_many, args=(main, "left"))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
            self.assertFalse(errors)
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            inbox = main.call({"action": "receive", "limit": 100})["messages"]
            ids = [message["id"] for message in inbox]
            self.assertEqual(len(ids), 40)
            self.assertEqual(ids, sorted(set(ids)))
            self.assertEqual({message["sender"] for message in inbox}, {"left", "right"})
            self.assertEqual(len(left.call({"action": "receive"})["messages"]), 20)
            self.assertEqual(right.call({"action": "receive"})["messages"], [])

    def test_broadcast_and_cursor_pagination(self):
        import tempfile
        from pathlib import Path
        from clu.agents.mailbox import FileMailbox
        from clu.tools import MailboxTool

        with tempfile.TemporaryDirectory() as directory:
            backend = FileMailbox(Path(directory) / "mailboxes")
            main = MailboxTool(backend, "pair", "main", "orchestrator")
            worker = MailboxTool(backend, "pair", "worker", "worker")
            other = MailboxTool(backend, "pair", "other", "worker")
            sent = main.call({"action": "send", "recipient": "*", "content": "status?"})
            first = worker.call({"action": "receive", "limit": 1})["messages"]
            second = other.call({"action": "receive"})["messages"]
            self.assertEqual(first[0]["id"], sent["message"]["id"])
            self.assertEqual(second[0]["content"], "status?")
            self.assertEqual(worker.call({"action": "receive", "after_id": first[0]["id"]})["messages"], [])

    def test_file_logs_are_readable_and_corrupt_or_pending_files_are_ignored(self):
        import json
        import tempfile
        from pathlib import Path
        from clu.agents.mailbox import FileMailbox
        from clu.tools import MailboxTool

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "mailboxes"
            backend = FileMailbox(root)
            sender = MailboxTool(backend, "pair", "main", "orchestrator")
            receiver = MailboxTool(backend, "pair", "worker", "worker")
            sent = sender.call({"action": "send", "recipient": "worker", "content": "visible log ✓"})
            message_dir = next(root.glob("*/messages"))
            log_path = next(message_dir.glob("*.json"))
            on_disk = json.loads(log_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["content"], "visible log ✓")
            self.assertEqual(on_disk["id"], sent["message"]["id"])
            (message_dir / "99999999999999999999.json").write_text("{unfinished", encoding="utf-8")
            (message_dir / ".pending-crash").write_text("{unfinished", encoding="utf-8")
            received = receiver.call({"action": "receive"})["messages"]
            self.assertEqual([message["content"] for message in received], ["visible log ✓"])

    def test_parent_can_write_before_worker_exists_and_child_receives_queued_message(self):
        import tempfile
        from pathlib import Path
        from clu.agents.mailbox import FileMailbox
        from clu.tools import MailboxTool

        with tempfile.TemporaryDirectory() as directory:
            backend = FileMailbox(Path(directory) / "mailboxes")
            parent = MailboxTool(backend, "pair", "main", "orchestrator")
            queued = parent.call({"action": "send", "recipient": "*", "content": "Initial shared task context"})
            worker = MailboxTool(backend, "pair", "worker", "test")
            messages = worker.call({"action": "receive"})["messages"]
            self.assertEqual(messages[0]["content"], "Initial shared task context")
            self.assertEqual(messages[0]["id"], queued["message"]["id"])
