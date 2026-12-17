import unittest

from clu.evals.terminal_bench_prompts import (
    TERMINAL_BENCH_SYSTEM_PROMPT,
    prepare_terminal_bench_task,
)


class TerminalBenchPromptTest(unittest.TestCase):
    def test_generic_policy_directs_execution_and_end_to_end_verification(self):
        prompt = TERMINAL_BENCH_SYSTEM_PROMPT.lower()
        self.assertIn("using the available shell tool", prompt)
        self.assertIn("not respond with a tutorial", prompt)
        self.assertIn("official checks", prompt)
        self.assertIn("/tests/", prompt)
        self.assertIn("same external interface", prompt)
        self.assertIn("do not guess a numeric result", prompt)
        self.assertIn("subagent tool", prompt)
        self.assertIn("general execution instructions", prompt)
        self.assertIn("ground material factual status claims in observed", prompt)
        self.assertIn("distinguish inference from verified state", prompt)
        self.assertIn("never invent test results", prompt)
        self.assertIn("authorized terminal-bench", prompt)
        self.assertIn("conserve disk", prompt)
        self.assertIn("do not assume a fixed path", prompt)

    def test_prompt_contains_no_task_specific_solution_or_answer(self):
        prompt = TERMINAL_BENCH_SYSTEM_PROMPT.lower()
        for answer in ("e2e4", "g2g4", "79586", "63841", "main branch content"):
            self.assertNotIn(answer, prompt)

    def test_canonical_task_instruction_is_passed_through_unchanged(self):
        instruction = "Solve this task.\nDo not change output format.  "
        self.assertEqual(prepare_terminal_bench_task(instruction), instruction)


if __name__ == "__main__":
    unittest.main()
