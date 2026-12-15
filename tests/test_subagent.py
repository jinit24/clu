import unittest
from unittest.mock import Mock

from clu.agents.base_agent import BaseAgent
from clu.agents.subagent import SubagentTool
from clu.tools.bash import BashTool
from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT


class SubagentToolTests(unittest.TestCase):
    def test_child_receives_task_and_returns_accounted_bounded_result(self):
        child = Mock()
        child.run.return_value = {"role": "assistant", "content": "found src/a.py:10"}
        child.cost_usd = 0.02
        child.loop_count = 2
        factory = Mock(return_value=child)
        tool = SubagentTool(factory, max_children=1)

        result = tool.call({"task": "find the parser"})

        factory.assert_called_once_with()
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
            self.assertEqual(director.system_prompt, BASE_AGENT_SYSTEM_PROMPT)
            self.assertIn("bounded Clu worker", child.system_prompt)
            self.assertIn("Treat worker reports as leads", director.system_prompt)
