import unittest

from clu.prompts.base_agent import BASE_AGENT_SYSTEM_PROMPT


class CodebaseWorkflowPromptTests(unittest.TestCase):
    def test_repository_bug_hunts_use_an_evidence_based_search_and_test_workflow(self):
        expected_guidance = (
            "repository guidance",
            "current Git status",
            "targeted searches",
            "Read relevant files and their callers",
            "enumerate relevant production modules",
            "Code that looks unusual is only a lead",
            "evidence-based candidate list",
            "regression coverage for each confirmed bug",
            "passing weak public suite as proof",
            "If output is truncated, narrow the search",
            "Contract before suite",
            "Conflict priority",
            "Property-level verify",
            "Hunt completeness",
            "Prefer contracts over aesthetics",
            "One plausible fix is not completion",
        )
        for guidance in expected_guidance:
            with self.subTest(guidance=guidance):
                self.assertIn(guidance, BASE_AGENT_SYSTEM_PROMPT)

    def test_sweep_guidance_preserves_user_work_and_requires_bounded_search(self):
        self.assertIn("Preserve existing user changes", BASE_AGENT_SYSTEM_PROMPT)
        self.assertIn("exclude generated/vendor directories", BASE_AGENT_SYSTEM_PROMPT)
        self.assertIn("smallest complete fix", BASE_AGENT_SYSTEM_PROMPT)
        self.assertIn("Report what was and was not verified", BASE_AGENT_SYSTEM_PROMPT)

    def test_open_ended_hunts_scale_effort_without_task_recipes(self):
        prompt = BASE_AGENT_SYSTEM_PROMPT
        self.assertIn("Scale effort to the task", prompt)
        self.assertIn("sustained, systematic work", prompt)
        self.assertIn("treat it as a hunt", prompt)
        self.assertIn("satisfy the runnable oracle", prompt)
        self.assertIn("self-authored", prompt)
        self.assertIn("adversarial check", prompt)
        self.assertIn("Prefer in-repo sources", prompt)
        self.assertIn("One mismatch plus a register dump is not done", prompt)
        self.assertIn("## Contract register", prompt)
        self.assertIn("regression guards only", prompt)
        self.assertIn("not a stop condition", prompt)
        self.assertIn("filling verdicts", prompt)
        # No golden-task or SWE-sweep overfitting.
        for leak in (
            "singleflight",
            "json_lines",
            "bool coercion",
            "34_cache",
            "40_sweep",
            "62_json",
            "swe-sweep",
            "SWE-sweep",
            "shell_completion",
            "batch()",
        ):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, prompt)


if __name__ == "__main__":
    unittest.main()
