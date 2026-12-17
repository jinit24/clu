import unittest
from unittest.mock import Mock

from clu.agents.base_agent import BaseAgent
from clu.agents.progress_policy import (
    goal_fade_reminder,
    nudge_fatigue_should_exit,
    nudge_for_progress_reason,
    progress_pattern_reason,
    proposed_action_while_no_progress_reason,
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


def _poll(status: str = "running") -> dict:
    return {
        "name": "subagent",
        "args": {"action": "poll", "session_id": "s1"},
        "content": {"status": status, "session_id": "s1"},
    }


class ProgressPolicyUnitTests(unittest.TestCase):
    def test_explore_without_commitment(self):
        history = [
            _bash("rg TODO src"),
            _bash("find . -name '*.py'"),
            _bash("cat README.md"),
            _bash("ls -la"),
            _bash("head -n 20 app.py"),
            _bash("grep -r foo ."),
        ]
        self.assertEqual(
            progress_pattern_reason(history, nudge_count=0, max_nudges=3),
            "explore_no_commit",
        )
        self.assertIn("committing", nudge_for_progress_reason("explore_no_commit").lower())

    def test_verify_theater(self):
        history = [
            _bash("pytest -q", stdout="===== 3 passed =====", exit_code=0),
            _bash("pytest -q", stdout="===== 3 passed =====", exit_code=0),
            _bash("pytest -q", stdout="===== 3 passed =====", exit_code=0),
        ]
        self.assertEqual(
            progress_pattern_reason(history, nudge_count=0, max_nudges=3),
            "verify_theater",
        )

    def test_parallel_thrash(self):
        history = [_poll() for _ in range(4)]
        self.assertEqual(
            progress_pattern_reason(history, nudge_count=0, max_nudges=3),
            "parallel_thrash",
        )

    def test_dirty_workspace(self):
        history = [
            _bash("git status", stdout="You have unmerged paths."),
            _bash("git status", stdout="both modified: app.py\n<<<<<<<"),
            _bash("git status", stdout="fix conflicts and then commit"),
        ]
        self.assertEqual(
            progress_pattern_reason(history, nudge_count=0, max_nudges=3),
            "dirty_workspace",
        )

    def test_dirty_leftover_process_and_half_apply(self):
        ports = [
            _bash("python app.py", stderr="Address already in use", exit_code=1),
            _bash("python app.py", stderr="bind: Address already in use", exit_code=1),
            _bash("python app.py", stderr="Port is already allocated", exit_code=1),
        ]
        self.assertEqual(
            progress_pattern_reason(ports, nudge_count=0, max_nudges=3),
            "dirty_workspace",
        )
        half = [
            _bash("sed -i 's/a/b/' app.py"),
            _bash("git status", stdout="Changes not staged for commit:\n  modified: app.py"),
            _bash("git status", stdout="Changes to be committed:\n  modified: app.py"),
            _bash("git status", stdout="Untracked files:\n  tmp.out"),
        ]
        self.assertEqual(
            progress_pattern_reason(half, nudge_count=0, max_nudges=3),
            "dirty_workspace",
        )

    def test_irreversible_dig(self):
        history = [
            _bash("rm -rf /tmp/work/data"),
            _bash("find / -name data 2>/dev/null"),
            _bash("rg missing data"),
            _bash("ls /tmp/work"),
        ]
        self.assertEqual(
            progress_pattern_reason(history, nudge_count=0, max_nudges=3),
            "irreversible_dig",
        )

    def test_stale_plan(self):
        history = [
            _bash("bad_cmd --run", stderr="failed", exit_code=1),
            _bash("cat notes.txt"),
            _bash("bad_cmd --run", stderr="failed", exit_code=1),
            _bash("ls"),
            _bash("bad_cmd --run", stderr="failed", exit_code=1),
        ]
        self.assertEqual(
            progress_pattern_reason(history, nudge_count=0, max_nudges=3),
            "stale_plan",
        )

    def test_stale_plan_same_failure_class_different_commands(self):
        history = [
            _bash("curl https://a.invalid", stderr="Could not resolve host", exit_code=6),
            _bash("cat README.md"),
            _bash("wget https://b.invalid", stderr="Could not resolve host", exit_code=4),
            _bash("ls"),
            _bash("curl -I https://c.invalid", stderr="Could not resolve host", exit_code=6),
        ]
        # Same failure class (network) returns after intervening explore — stale plan.
        self.assertEqual(
            progress_pattern_reason(history, nudge_count=0, max_nudges=3),
            "stale_plan",
        )

    def test_low_value_loops_near_ceiling(self):
        history = [
            _bash("rg x"),
            _bash("cat a"),
            _bash("find . -name y"),
            _bash("ls"),
            _bash("head z"),
        ]
        self.assertEqual(
            progress_pattern_reason(
                history,
                nudge_count=0,
                max_nudges=3,
                loop_count=7,
                max_loop_count=10,
            ),
            "low_value_loops",
        )

    def test_goal_fade_reminder(self):
        self.assertIsNone(goal_fade_reminder("fix auth", loop_count=3, last_reminded_loop=0, every=8))
        text = goal_fade_reminder("fix auth", loop_count=8, last_reminded_loop=0, every=8)
        self.assertIsNotNone(text)
        self.assertIn("fix auth", text)
        self.assertIsNone(goal_fade_reminder("fix auth", loop_count=10, last_reminded_loop=8, every=8))

    def test_blocks_more_explore_while_flagged(self):
        history = [
            _bash("rg TODO src"),
            _bash("find . -name '*.py'"),
            _bash("cat README.md"),
            _bash("ls -la"),
            _bash("head -n 20 app.py"),
            _bash("grep -r foo ."),
        ]
        reason = proposed_action_while_no_progress_reason(
            [{"name": "bash", "args": {"command": "rg bar src"}}],
            history,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "explore_no_commit")

    def test_nudge_fatigue_exit(self):
        history = [
            _bash("rg TODO src"),
            _bash("find . -name '*.py'"),
            _bash("cat README.md"),
            _bash("ls -la"),
            _bash("head -n 20 app.py"),
            _bash("grep -r foo ."),
        ]
        self.assertTrue(
            nudge_fatigue_should_exit(
                stuck_nudges=4,
                max_stuck_nudges=4,
                oscillation_nudges=3,
                max_oscillation_nudges=3,
                progress_nudges=4,
                max_progress_nudges=4,
                tool_call_history=history,
            )
        )
        self.assertFalse(
            nudge_fatigue_should_exit(
                stuck_nudges=0,
                max_stuck_nudges=4,
                oscillation_nudges=0,
                max_oscillation_nudges=3,
                progress_nudges=0,
                max_progress_nudges=4,
                tool_call_history=history,
            )
        )


class ProgressPolicyAgentTests(unittest.TestCase):
    def test_agent_nudges_on_explore_spiral(self):
        explores = [
            "rg TODO src",
            "find . -name '*.py'",
            "cat README.md",
            "ls -la src",
            "head -n 5 app.py",
            "grep -r foo src",
        ]
        turns = []
        for cmd in explores:
            turns.append(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"name": "bash", "args": {"command": cmd}}],
                    "extra": {"cost_usd": 0.0},
                }
            )
        turns.append({"role": "assistant", "content": "making a change", "extra": {"cost_usd": 0.0}})
        model = Mock()
        model.call.side_effect = turns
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
            max_oscillation_nudges=0,
            max_progress_nudges=3,
        )
        agent.max_loop_count = 12
        agent.run("implement the feature")
        nudged = any(
            "committing" in (msg.get("content") or "").lower()
            for call in model.call.call_args_list
            for msg in call.args[0]
            if msg.get("role") == "user"
        )
        self.assertTrue(nudged)

    def test_goal_fade_injected(self):
        model = Mock()
        # enough empty finishes to cross fade interval after tool-less turns won't work;
        # use tool turns then finish
        responses = []
        for i in range(8):
            responses.append(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"name": "bash", "args": {"command": f"echo step{i}"}}],
                    "extra": {"cost_usd": 0.0},
                }
            )
        responses.append({"role": "assistant", "content": "done", "extra": {"cost_usd": 0.0}})
        model.call.side_effect = responses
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
            max_oscillation_nudges=0,
            max_progress_nudges=0,
            goal_fade_every=4,
        )
        agent.max_loop_count = 20
        agent.run("ship the auth fix end to end")
        reminded = any(
            "goal reminder" in (msg.get("content") or "").lower()
            and "auth fix" in (msg.get("content") or "").lower()
            for call in model.call.call_args_list
            for msg in call.args[0]
            if msg.get("role") == "user"
        )
        self.assertTrue(reminded)


if __name__ == "__main__":
    unittest.main()
