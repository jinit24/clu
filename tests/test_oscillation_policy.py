import unittest
from unittest.mock import Mock

from clu.agents.base_agent import BaseAgent
from clu.agents.oscillation_policy import (
    nudge_for_oscillation_reason,
    oscillation_pattern_reason,
    proposed_action_while_oscillating_reason,
)


def _bash(command: str, stdout: str = "", stderr: str = "", exit_code: int = 0) -> dict:
    return {
        "name": "bash",
        "args": {"command": command},
        "content": {
            "command": command,
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
        },
    }


class OscillationPolicyUnitTests(unittest.TestCase):
    def test_detects_alternating_command_fingerprints(self):
        history = [
            _bash("sed -i 's/foo/bar/' app.py"),
            _bash("sed -i 's/bar/foo/' app.py"),
            _bash("sed -i 's/foo/bar/' app.py"),
            _bash("sed -i 's/bar/foo/' app.py"),
        ]
        self.assertEqual(
            oscillation_pattern_reason(history, nudge_count=0, max_nudges=3),
            "oscillating",
        )
        self.assertIn("flip-flop", nudge_for_oscillation_reason("oscillating").lower())

    def test_detects_write_then_git_undo_cycle(self):
        history = [
            _bash("printf 'v1\\n' > /tmp/task/app.py"),
            _bash("git checkout -- /tmp/task/app.py"),
            _bash("printf 'v2\\n' > /tmp/task/app.py"),
            _bash("git restore /tmp/task/app.py"),
        ]
        self.assertEqual(
            oscillation_pattern_reason(history, nudge_count=0, max_nudges=3),
            "oscillating",
        )

    def test_detects_content_ping_pong_on_same_path(self):
        history = [
            _bash("cat > /tmp/w/x.py <<'EOF'\nA\nEOF"),
            _bash("cat > /tmp/w/x.py <<'EOF'\nB\nEOF"),
            _bash("cat > /tmp/w/x.py <<'EOF'\nA\nEOF"),
            _bash("cat > /tmp/w/x.py <<'EOF'\nB\nEOF"),
        ]
        self.assertEqual(
            oscillation_pattern_reason(history, nudge_count=0, max_nudges=3),
            "oscillating",
        )

    def test_no_false_positive_on_progressing_edits(self):
        history = [
            _bash("sed -i 's/a/b/' app.py"),
            _bash("sed -i 's/c/d/' app.py"),
            _bash("sed -i 's/e/f/' app.py"),
            _bash("pytest -q"),
        ]
        self.assertIsNone(
            oscillation_pattern_reason(history, nudge_count=0, max_nudges=3)
        )

    def test_respects_nudge_budget(self):
        history = [
            _bash("cmd_a"),
            _bash("cmd_b"),
            _bash("cmd_a"),
            _bash("cmd_b"),
        ]
        self.assertIsNone(
            oscillation_pattern_reason(history, nudge_count=2, max_nudges=2)
        )

    def test_blocks_proposed_action_continuing_cycle(self):
        history = [
            _bash("approach_one --fix"),
            _bash("approach_two --fix"),
            _bash("approach_one --fix"),
            _bash("approach_two --fix"),
        ]
        reason = proposed_action_while_oscillating_reason(
            [{"name": "bash", "args": {"command": "approach_one --fix"}}],
            history,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "oscillating")


class OscillationPolicyAgentTests(unittest.TestCase):
    def test_agent_nudges_after_command_oscillation(self):
        flip_a = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bash", "args": {"command": "flip_a"}}],
            "extra": {"cost_usd": 0.0},
        }
        flip_b = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bash", "args": {"command": "flip_b"}}],
            "extra": {"cost_usd": 0.0},
        }
        model = Mock()
        model.call.side_effect = [
            flip_a,
            flip_b,
            flip_a,
            flip_b,
            {"role": "assistant", "content": "picking one approach", "extra": {"cost_usd": 0.0}},
        ]
        bash = Mock()
        bash.name = "bash"
        bash.schema = {"type": "function", "name": "bash"}
        bash.call.return_value = {"exit_code": 0, "stdout": "ok", "stderr": ""}
        agent = BaseAgent(
            model=model,
            tools=[bash],
            max_early_exit_nudges=0,
            max_keep_going_nudges=0,
            max_stuck_nudges=0,
            max_oscillation_nudges=3,
        )
        agent.max_loop_count = 10
        agent.run("fix the bug")
        nudged = any(
            "flip-flop" in (msg.get("content") or "").lower()
            or "oscillat" in (msg.get("content") or "").lower()
            for call in model.call.call_args_list
            for msg in call.args[0]
            if msg.get("role") == "user"
        )
        self.assertTrue(nudged)
        self.assertGreaterEqual(agent._oscillation_nudges, 1)

    def test_agent_blocks_continuing_oscillation(self):
        history = [
            _bash("flip_a"),
            _bash("flip_b"),
            _bash("flip_a"),
            _bash("flip_b"),
        ]
        continue_turn = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bash", "args": {"command": "flip_a"}}],
            "extra": {"cost_usd": 0.0},
        }
        bash = Mock()
        bash.name = "bash"
        bash.schema = {"type": "function", "name": "bash"}
        bash.call.return_value = {"exit_code": 0, "stdout": "", "stderr": ""}
        agent = BaseAgent(
            model=Mock(),
            tools=[bash],
            max_early_exit_nudges=0,
            max_keep_going_nudges=0,
            max_stuck_nudges=0,
            max_oscillation_nudges=3,
        )
        agent.max_loop_count = 5
        agent.tool_call_history = list(history)
        agent._ran = True
        agent._active_task = "fix"
        agent.add_to_context({"role": "system", "content": "sys"}, {"role": "user", "content": "fix"})
        out = agent._process_model_response(continue_turn)
        bash.call.assert_not_called()
        self.assertTrue(
            any(
                m.get("role") == "user"
                and ("flip-flop" in m.get("content", "").lower() or "oscillat" in m.get("content", "").lower())
                for m in out
            )
        )


if __name__ == "__main__":
    unittest.main()
