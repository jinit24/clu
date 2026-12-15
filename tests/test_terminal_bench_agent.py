import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.evals.terminal_bench_agent import build_terminal_bench_clu_agent
from clu.evals.terminal_bench_prompts import TERMINAL_BENCH_SYSTEM_PROMPT
from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT


class FakeShell:
    name = "bash"
    schema = {
        "type": "function",
        "name": "bash",
        "description": "fake harbor shell",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
            "additionalProperties": False,
        },
    }

    def call(self, args):
        return {"ok": True, "args": args}


class TerminalBenchAgentFactoryTest(unittest.TestCase):
    def test_uses_shared_factory_with_subagent_and_harbor_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(
                "os.environ",
                {
                    "CLU_MODEL": "demo-model",
                    "CLU_MAX_COST": "2",
                    "CLU_MAX_LOOPS": "7",
                    "CLU_TB_ENABLE_SUBAGENTS": "1",
                    "CLU_TOOLS_DIR": str(Path(directory) / "tools"),
                },
                clear=False,
            ):
                agent = build_terminal_bench_clu_agent(
                    shell_tool_factory=FakeShell,
                    model_provider="demo",
                )

        self.assertEqual(agent.system_prompt, TERMINAL_BENCH_SYSTEM_PROMPT)
        self.assertIn("subagent", agent.tools)
        self.assertIn("bash", agent.tools)
        self.assertIsInstance(agent.tools["bash"], FakeShell)
        self.assertNotIn("web_search", agent.tools)
        self.assertEqual(agent.max_loop_count, 7)

        child = agent.tools["subagent"].agent_factory()
        self.assertEqual(child.system_prompt, SUBAGENT_SYSTEM_PROMPT)
        self.assertIsInstance(child.tools["bash"], FakeShell)
        self.assertNotIn("subagent", child.tools)

    def test_can_disable_subagents_via_env(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(
                "os.environ",
                {
                    "CLU_MODEL": "demo-model",
                    "CLU_TB_ENABLE_SUBAGENTS": "0",
                    "CLU_TOOLS_DIR": str(Path(directory) / "tools"),
                },
                clear=False,
            ):
                agent = build_terminal_bench_clu_agent(
                    shell_tool_factory=FakeShell,
                    model_provider="demo",
                )
        self.assertNotIn("subagent", agent.tools)
        self.assertIsInstance(agent.tools["bash"], FakeShell)


if __name__ == "__main__":
    unittest.main()
