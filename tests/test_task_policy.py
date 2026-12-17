import unittest

from clu.agents.task_policy import (
    is_open_ended_task,
    needs_in_repo_research,
    nudge_for_reason,
    premature_finish_reason,
)


class TaskPolicyTests(unittest.TestCase):
    def test_detects_open_ended_discoverable_bug_hunts(self):
        task = (
            "Your task is to fix all REPOSITORY DISCOVERABLE BUGS in the repository. "
            "Explore the code, find as many real bugs as you can, and fix them."
        )
        self.assertTrue(is_open_ended_task(task))
        self.assertTrue(needs_in_repo_research(task))

    def test_narrow_file_line_fix_is_not_open_ended(self):
        task = "Only fix the off-by-one in src/parser.py:42"
        self.assertFalse(is_open_ended_task(task))
        self.assertFalse(needs_in_repo_research(task))


    def test_simple_question_skips_research_gate(self):
        self.assertFalse(needs_in_repo_research("What is 2+2?"))
        self.assertIsNone(
            premature_finish_reason(
                "What is 2+2?",
                {"role": "assistant", "content": "4"},
                [],
                available_tools=["bash"],
                nudge_count=0,
                max_nudges=3,
            )
        )

    def test_rejects_zero_tool_finish_on_vague_code_work(self):
        task = "The codebase feels unfamiliar—please fix bugs you notice."
        reason = premature_finish_reason(
            task,
            {"role": "assistant", "content": "Looks fine to me."},
            [],
            available_tools=["bash"],
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "no_research")

    def test_stops_nudging_after_cap(self):
        task = "Find as many bugs as you can and fix them."
        reason = premature_finish_reason(
            task,
            {"role": "assistant", "content": "done"},
            [],
            available_tools=["bash"],
            nudge_count=3,
            max_nudges=3,
        )
        self.assertIsNone(reason)

    def test_rejects_capability_denial_when_tools_exist(self):
        reason = premature_finish_reason(
            "Open Google Chrome to example.com",
            {"role": "assistant", "content": "I don't have any tools to open a browser."},
            [],
            available_tools=["bash", "memory"],
            nudge_count=0,
            max_nudges=6,
        )
        self.assertEqual(reason, "capability_denial")
        nudge = nudge_for_reason(reason, available_tools=["bash", "memory"])
        self.assertIn("`bash`", nudge)
        self.assertIn("Do not claim tools are unavailable", nudge)

    def test_rejects_give_up_without_trying_tools(self):
        reason = premature_finish_reason(
            "Check whether redis is running locally",
            {"role": "assistant", "content": "I'm unable to check that. You'll need to run it yourself."},
            [],
            available_tools=["bash"],
            nudge_count=0,
            max_nudges=6,
        )
        self.assertEqual(reason, "gave_up_without_tools")

    def test_rejects_action_request_with_zero_tools(self):
        reason = premature_finish_reason(
            "Open Google Chrome",
            {"role": "assistant", "content": "Sure, Chrome should be available on your Mac."},
            [],
            available_tools=["bash"],
            nudge_count=0,
            max_nudges=6,
        )
        self.assertEqual(reason, "action_without_tools")

    def test_allows_simple_answer_when_no_give_up_or_action(self):
        self.assertIsNone(
            premature_finish_reason(
                "Thanks!",
                {"role": "assistant", "content": "You're welcome."},
                [],
                available_tools=["bash"],
                nudge_count=0,
                max_nudges=6,
            )
        )

    def test_keep_going_nudge_text_mimics_user(self):
        text = nudge_for_reason("keep_going", available_tools=["bash"])
        self.assertIn("Don't ask me", text)
        self.assertIn("Go deeper", text)
        self.assertIn("`bash`", text)


if __name__ == "__main__":
    unittest.main()
