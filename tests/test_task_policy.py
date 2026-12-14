import unittest

from clu.agents.task_policy import (
    code_edit_before_register_reason,
    contract_register_present,
    is_open_ended_task,
    needs_in_repo_research,
    premature_finish_reason,
    production_paths_touched,
    requires_contract_register,
    tests_only_completion_claim,
)


_REGISTER = (
    "## Contract register\n"
    "- **core**: docstring on `write_usage` — usage line even when args empty; verify formatter output.\n"
    "- **types**: `Path` doc — resolve_path resolves symlinks; check convert on symlink fixture.\n"
    "- **parser**: README CLI semantics — envvar + flag_value; small invoke snippet.\n"
)


class TaskPolicyTests(unittest.TestCase):
    def test_detects_open_ended_discoverable_bug_hunts(self):
        task = (
            "Your task is to fix all REPOSITORY DISCOVERABLE BUGS in the repository. "
            "Explore the code, find as many real bugs as you can, and fix them."
        )
        self.assertTrue(is_open_ended_task(task))
        self.assertTrue(requires_contract_register(task))
        self.assertTrue(needs_in_repo_research(task))

    def test_contract_hunt_from_expected_behavior_wording(self):
        task = "Fix bugs whose EXPECTED BEHAVIOR is in user-facing documentation."
        self.assertFalse(is_open_ended_task(task))
        self.assertTrue(requires_contract_register(task))

    def test_narrow_file_line_fix_is_not_open_ended(self):
        task = "Only fix the off-by-one in src/parser.py:42"
        self.assertFalse(is_open_ended_task(task))
        self.assertFalse(requires_contract_register(task))
        self.assertFalse(needs_in_repo_research(task))

    def test_contract_register_detection(self):
        task = "Fix all discoverable bugs."
        self.assertTrue(
            contract_register_present(
                [{"role": "assistant", "content": _REGISTER}],
                task=task,
            )
        )
        self.assertTrue(
            contract_register_present(
                [{"role": "assistant", "content": "## Contract register\n- one row\n"}],
                task=task,
            )
        )

    def test_tests_only_claim(self):
        self.assertTrue(tests_only_completion_claim("Targeted suite: 207 passed. Done."))
        self.assertFalse(
            tests_only_completion_claim(
                "Contract register reviewed. Three contract mismatches fixed; "
                "remaining candidates documented."
            )
        )

    def test_blocks_mutating_bash_before_register(self):
        task = "Fix all repository discoverable bugs."
        reason = code_edit_before_register_reason(
            task,
            [{"name": "bash", "args": {"command": "sed -i 's/a/b/' src/foo.py"}}],
            [],
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "edit_before_register")

    def test_allows_production_edit_after_register(self):
        task = "Fix all repository discoverable bugs."
        reason = code_edit_before_register_reason(
            task,
            [{"name": "bash", "args": {"command": "sed -i 's/a/b/' src/foo.py"}}],
            [{"role": "assistant", "content": _REGISTER}],
            nudge_count=0,
            max_nudges=3,
        )
        self.assertIsNone(reason)

    def test_open_ended_hunt_rejects_finish_after_few_tool_calls(self):
        task = "Find as many bugs as you can and fix them."
        history = [{"name": "bash", "args": {"command": "rg bug src"}, "content": "ok"}] * 5
        reason = premature_finish_reason(
            task,
            {"role": "assistant", "content": "No clear bugs found yet."},
            history,
            messages=[{"role": "assistant", "content": _REGISTER}],
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "early_open_ended")

    def test_simple_question_skips_research_gate(self):
        self.assertFalse(needs_in_repo_research("What is 2+2?"))
        self.assertIsNone(
            premature_finish_reason(
                "What is 2+2?",
                {"role": "assistant", "content": "4"},
                [],
                messages=[],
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
            messages=[],
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "no_research")

    def test_rejects_tests_only_finish_on_contract_hunt(self):
        task = "Fix all discoverable bugs."
        history = [{"name": "bash", "args": {}, "content": "ok"}] * 10
        messages = [{"role": "assistant", "content": _REGISTER}]
        reason = premature_finish_reason(
            task,
            {"role": "assistant", "content": "Targeted suite: 207 passed. No more work."},
            history,
            messages=messages,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "tests_only_exit")

    def test_rejects_single_fix_claim_on_open_ended_task(self):
        task = "Find as many bugs as you can and fix them."
        history = [{"name": "bash", "args": {}, "content": "ok"}] * 10
        reason = premature_finish_reason(
            task,
            {
                "role": "assistant",
                "content": (
                    "## Contract register\n"
                    "- core: doc\n- types: doc\n- parser: doc\n"
                    "Implemented one repository-discoverable bug fix. compileall passed."
                ),
            },
            history,
            messages=[],
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "no_contract_register")

    def test_allows_honest_partial_coverage_exit(self):
        task = "Fix all discoverable bugs you can find."
        history = [
            {"name": "bash", "args": {"command": "sed -i 's/a/b/' src/core.py"}, "content": "ok"},
            {"name": "bash", "args": {"command": "sed -i 's/a/b/' src/types.py"}, "content": "ok"},
            {"name": "bash", "args": {"command": "rg Path src"}, "content": "ok"},
        ] * 3
        messages = [{"role": "assistant", "content": _REGISTER}]
        reason = premature_finish_reason(
            task,
            {
                "role": "assistant",
                "content": (
                    "Fixed three contract mismatches per the register. Remaining "
                    "candidates in cli/ and utils/ were left unfixed because pytest "
                    "is missing."
                ),
            },
            history,
            messages=messages,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertIsNone(reason)

    def test_counts_production_paths_from_mutating_bash(self):
        history = [
            {"name": "bash", "args": {"command": "sed -i 's/a/b/' src/click/types.py"}, "content": ""},
            {"name": "bash", "args": {"command": "cat tests/test_types.py"}, "content": ""},
            {"name": "bash", "args": {"command": "python -c \"open('src/click/core.py','w').write('x')\""}, "content": ""},
        ]
        paths = production_paths_touched(history)
        self.assertIn("src/click/types.py", paths)
        self.assertIn("src/click/core.py", paths)
        self.assertTrue(all("test" not in p.lower() for p in paths))

    def test_stops_nudging_after_cap(self):
        task = "Find as many bugs as you can and fix them."
        reason = premature_finish_reason(
            task,
            {"role": "assistant", "content": "done"},
            [],
            messages=[],
            nudge_count=3,
            max_nudges=3,
        )
        self.assertIsNone(reason)


if __name__ == "__main__":
    unittest.main()
