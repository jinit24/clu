import unittest

from clu.prompts.adversarial_pair import (
    ADVERSARIAL_COMMUNICATION_PROTOCOL,
    ADVERSARIAL_VERIFIER_ADDENDUM,
)
from clu.prompts.base_agent import BASE_AGENT_SYSTEM_PROMPT
from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT


class CodebaseWorkflowPromptTests(unittest.TestCase):
    def test_prompt_provides_proportionate_evidence_and_uncertainty_guidance(self):
        for phrase in (
            "Support material factual claims with evidence appropriate to their stakes",
            "Prefer primary/authoritative sources",
            "If sources conflict",
            "Distinguish verified facts from inference",
            "never invent sources, quotes, observations, or test results",
            "Keep citations proportional",
            "Do not research or add citations when they do not help",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, BASE_AGENT_SYSTEM_PROMPT)

    def test_delegation_and_tool_loop_are_proportionate_to_task_complexity(self):
        prompt = BASE_AGENT_SYSTEM_PROMPT
        for phrase in (
            "Avoid delegating simple or well-scoped tasks",
            "do not start subagents or adversarial agents unless the task is complex or broad",
            "independent parallel work is likely to improve the result",
            "prioritize concrete progress over process",
            "a useful artifact, a substantive finding, or a specific evidence-backed blocker",
            "poll workers only when a meaningful update is due",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, prompt)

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

    def test_specific_coding_issues_use_a_focused_reproduce_fix_verify_loop(self):
        prompt = BASE_AGENT_SYSTEM_PROMPT
        for phrase in (
            "For a specific coding issue or feature request",
            "inspect the relevant implementation, callers, and nearby tests",
            "Reproduce the reported problem or establish a baseline",
            "smallest complete change",
            "add a regression test",
            "Run the narrowest relevant test first",
            "Review the final diff",
            "verify the user-visible behavior",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, prompt)

    def test_substantive_research_uses_a_communicating_skeptical_pair(self):
        # Researcher/tester pair guidance lives on the worker prompt; hostile
        # pair orchestration is opt-in via adversarial prompts.
        for phrase in (
            "researcher/tester pair",
            "evidence-backed draft",
            "invite falsification",
            "mailbox",
            "Do not claim consensus",
        ):
            with self.subTest(prompt="subagent", phrase=phrase):
                self.assertIn(phrase, SUBAGENT_SYSTEM_PROMPT)
        for phrase in (
            "**exactly one** adversarial pair",
            "start_pair",
            "CONSENSUS:",
            "UNRESOLVED:",
        ):
            with self.subTest(prompt="adversarial", phrase=phrase):
                self.assertIn(phrase, ADVERSARIAL_VERIFIER_ADDENDUM)
        self.assertIn("Do not manufacture consensus", ADVERSARIAL_COMMUNICATION_PROTOCOL)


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
        self.assertIn("working register", prompt)
        self.assertIn("regression guards only", prompt)
        self.assertIn("not a completion gate", prompt)
        self.assertIn("continued contradiction search", prompt)
        self.assertIn("a probe failure is not the only valid evidence", prompt)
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

    def test_test_gap_search_promotes_coverage_probes_and_right_sized_delegation(self):
        prompt = BASE_AGENT_SYSTEM_PROMPT
        for phrase in (
            "reproducible baseline",
            "real line and branch coverage",
            "including child processes",
            "Connect behavior to tests",
            "Prioritize probes by impact, likelihood, and information gained",
            "Assess test strength as well as coverage",
            "Delegate broad investigations",
            "shared baseline",
            "non-overlapping unit",
            "coverage or speed benefit justifies coordination cost",
            "may execute calls sequentially",
            "acceptance criteria",
            "file ownership",
            "The lead agent owns orchestration",
            "no fixed team size",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, prompt)
        for example in (
            "Coverage audit",
            "Workflow/test map",
            "Focused probe",
            "Separate boundary review",
        ):
            with self.subTest(example=example):
                self.assertIn(example, prompt)
        self.assertIn("Do not edit files", prompt)
        self.assertIn("Do not change code", prompt)
        self.assertIn("do not change production code", prompt)
        self.assertIn("exact command and output, minimal reproducer", prompt)

    def test_bug_hunt_uses_three_comparison_surfaces_without_layer_gates(self):
        prompt = BASE_AGENT_SYSTEM_PROMPT
        for phrase in (
            "inside a unit (L1)",
            "between units (L2)",
            "across the system (L3)",
            "search lenses rather than gates",
            "not three mandatory tests or completion gates",
            "Docs may be incomplete or stale",
            "caller assumptions",
            "uncertain",
            "mutate public-API inputs and environment conditions",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, prompt)
        self.assertIn("Existing tests are regression evidence", prompt)



if __name__ == "__main__":
    unittest.main()
