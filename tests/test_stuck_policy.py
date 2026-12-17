import unittest
from unittest.mock import Mock

from clu.agents.base_agent import BaseAgent
from clu.agents.stuck_policy import (
    classify_command,
    classify_failure,
    env_ceiling_exit_reason,
    nudge_for_stuck_reason,
    proposed_action_while_stuck_reason,
    proposed_inventory_while_stuck_reason,
    stuck_pattern_reason,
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


def _subagent_poll(status: str = "running") -> dict:
    return {
        "name": "subagent",
        "args": {"action": "poll", "session_id": "abc", "task": None},
        "content": {"status": status, "session_id": "abc"},
    }


class StuckPolicyUnitTests(unittest.TestCase):
    def test_classify_disk_and_apt_failures(self):
        self.assertEqual(
            classify_failure(
                _bash("apt-get install -y git", stderr="E: You don't have enough free space in /var/cache/apt/archives/.")
            ),
            "disk_full",
        )
        self.assertEqual(
            classify_failure(
                _bash("apt-get update", stderr="E: The repository is not signed.\nUnable to locate package git")
            ),
            "apt_broken",
        )
        self.assertEqual(
            classify_failure(_bash("heavy", stderr="Cannot allocate memory", exit_code=1)),
            "oom",
        )
        self.assertEqual(
            classify_failure(_bash("write", stderr="Disk quota exceeded", exit_code=1)),
            "quota",
        )
        self.assertIsNone(classify_failure(_bash("echo ok", stdout="ok")))

    def test_env_ceiling_exits_on_repeated_disk_or_oom(self):
        disk = [
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("apt-get install -y nginx", stderr="No space left on device"),
            _bash("apt-get install -y curl", stderr="No space left on device"),
        ]
        self.assertEqual(env_ceiling_exit_reason(disk), "EnvCeilingExceeded:disk_full")
        oom = [
            _bash("compile", stderr="out of memory", exit_code=137),
            _bash("compile", stderr="Cannot allocate memory", exit_code=1),
            _bash("compile", stderr="std::bad_alloc", exit_code=1),
        ]
        self.assertEqual(env_ceiling_exit_reason(oom), "EnvCeilingExceeded:oom")

    def test_classify_general_failure_family(self):
        cases = [
            (_bash("touch /root/x", stderr="Permission denied"), "permission"),
            (_bash("curl https://example.invalid", stderr="Could not resolve host"), "network"),
            (_bash("curl http://127.0.0.1:8080/", stderr="Connection refused"), "service"),
            (_bash("git merge feature", stderr="CONFLICT (content): Merge conflict in a.py"), "git_conflict"),
            (_bash("pytest -q", stdout="===== failures =====", exit_code=1), "build_test"),
            (_bash("cat /nope", stderr="No such file or directory", exit_code=1), "missing_path"),
            (_bash("foobin --help", stderr="foobin: command not found", exit_code=127), "command_missing"),
            (_bash("rg NOMATCH_TOKEN_XYZ src", stdout="", exit_code=1), "empty_search"),
            (_subagent_poll("running"), "subagent_poll"),
        ]
        for entry, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(classify_failure(entry), expected)

    def test_classify_inventory_cleanup_install(self):
        self.assertEqual(classify_command(_bash("df -h /; du -xhd1 /")), "inventory")
        self.assertEqual(classify_command(_bash("apt-get clean; rm -rf /var/lib/apt/lists/*")), "cleanup")
        self.assertEqual(classify_command(_bash("apt-get install -y git")), "install")
        self.assertEqual(classify_command(_bash("pytest -q")), "build")
        self.assertEqual(classify_command(_subagent_poll()), "subagent_poll")

    def test_stuck_disk_after_repeated_failures(self):
        history = [
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("df -h /"),
            _bash("apt-get install -y git", stderr="not enough free space in /var/cache/apt"),
            _bash("du -xhd1 /"),
            _bash("apt-get install -y nginx", stderr="No space left on device"),
        ]
        self.assertEqual(
            stuck_pattern_reason(history, nudge_count=0, max_nudges=3, hit_threshold=3),
            "stuck_disk",
        )
        self.assertIn("aggressive cleanup", nudge_for_stuck_reason("stuck_disk").lower())

    def test_stuck_disk_inventory_without_cleanup(self):
        history = [
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("df -h /"),
            _bash("du -xhd1 /"),
            _bash("find / -xdev -type f -size +100M"),
        ]
        self.assertEqual(
            stuck_pattern_reason(history, nudge_count=0, max_nudges=3, hit_threshold=3),
            "stuck_disk",
        )

    def test_stuck_on_permission_network_build_poll(self):
        perm = [
            _bash("install x /usr/bin/x", stderr="Permission denied"),
            _bash("install x /usr/bin/x", stderr="Permission denied"),
            _bash("install x /usr/bin/x", stderr="Operation not permitted"),
        ]
        self.assertEqual(
            stuck_pattern_reason(perm, nudge_count=0, max_nudges=3, hit_threshold=3),
            "stuck_permission",
        )
        net = [
            _bash("curl https://bad.example", stderr="Could not resolve host"),
            _bash("curl https://bad.example", stderr="Could not resolve host"),
            _bash("curl https://bad.example", stderr="Could not resolve host"),
        ]
        self.assertEqual(
            stuck_pattern_reason(net, nudge_count=0, max_nudges=3, hit_threshold=3),
            "stuck_network",
        )
        build = [
            _bash("pytest -q", stdout="===== failures =====", exit_code=1),
            _bash("pytest -q", stdout="===== failures =====", exit_code=1),
            _bash("pytest -q", stdout="===== failures =====", exit_code=1),
        ]
        self.assertEqual(
            stuck_pattern_reason(build, nudge_count=0, max_nudges=3, hit_threshold=3),
            "stuck_build",
        )
        polls = [_subagent_poll("running") for _ in range(3)]
        self.assertEqual(
            stuck_pattern_reason(polls, nudge_count=0, max_nudges=3, hit_threshold=3),
            "stuck_poll",
        )

    def test_respects_nudge_budget(self):
        history = [
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("apt-get install -y git", stderr="No space left on device"),
        ]
        self.assertIsNone(
            stuck_pattern_reason(history, nudge_count=3, max_nudges=3, hit_threshold=3)
        )

    def test_blocks_proposed_inventory_while_stuck(self):
        history = [
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("apt-get install -y git", stderr="No space left on device"),
        ]
        reason = proposed_inventory_while_stuck_reason(
            [{"name": "bash", "args": {"command": "df -h /; du -sh /*"}}],
            history,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "stuck_disk")

    def test_blocks_proposed_poll_while_service_stuck(self):
        history = [
            _bash("curl http://127.0.0.1:8080/", stderr="Connection refused"),
            _bash("curl http://127.0.0.1:8080/", stderr="Connection refused"),
            _bash("curl http://127.0.0.1:8080/", stderr="Connection refused"),
        ]
        reason = proposed_action_while_stuck_reason(
            [{"name": "bash", "args": {"command": "curl -s http://127.0.0.1:8080/"}}],
            history,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "stuck_service")

    def test_blocks_identical_command_while_permission_stuck(self):
        history = [
            _bash("touch /root/x", stderr="Permission denied", exit_code=1),
            _bash("touch /root/x", stderr="Permission denied", exit_code=1),
            _bash("touch /root/x", stderr="Permission denied", exit_code=1),
        ]
        reason = proposed_action_while_stuck_reason(
            [{"name": "bash", "args": {"command": "touch /root/x"}}],
            history,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "stuck_permission")


class StuckPolicyAgentTests(unittest.TestCase):
    def test_agent_nudges_after_repeated_permission_failures(self):
        # Disk ceilings hard-exit; use permission storms to cover the nudge path.
        model = Mock()
        fail = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bash", "args": {"command": "touch /root/x"}}],
            "extra": {"cost_usd": 0.0},
        }
        model.call.side_effect = [
            fail,
            fail,
            fail,
            {"role": "assistant", "content": "changing approach", "extra": {"cost_usd": 0.0}},
        ]
        bash = Mock()
        bash.name = "bash"
        bash.schema = {"type": "function", "name": "bash"}
        bash.call.return_value = {
            "command": "touch /root/x",
            "exit_code": 1,
            "stdout": "",
            "stderr": "Permission denied",
        }
        agent = BaseAgent(
            model=model,
            tools=[bash],
            max_early_exit_nudges=0,
            max_keep_going_nudges=0,
            max_stuck_nudges=3,
        )
        agent.max_loop_count = 10
        agent.run("write a marker file")
        nudged = any(
            "permission-denied" in (msg.get("content") or "").lower()
            or "permission denied" in (msg.get("content") or "").lower()
            for call in model.call.call_args_list
            for msg in call.args[0]
            if msg.get("role") == "user"
        )
        self.assertTrue(nudged)
        self.assertGreaterEqual(agent._stuck_nudges, 1)

    def test_agent_blocks_inventory_after_stuck(self):
        history = [
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("apt-get install -y git", stderr="No space left on device"),
            _bash("apt-get install -y git", stderr="No space left on device"),
        ]
        inventory_turn = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bash", "args": {"command": "df -h /; du -xhd1 /"}}],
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
            max_stuck_nudges=3,
        )
        agent.max_loop_count = 5
        agent.tool_call_history = list(history)
        agent._ran = True
        agent._active_task = "fix space"
        agent.add_to_context({"role": "system", "content": "sys"}, {"role": "user", "content": "fix"})
        out = agent._process_model_response(inventory_turn)
        bash.call.assert_not_called()
        self.assertTrue(any(m.get("role") == "user" and "cleanup" in m.get("content", "").lower() for m in out))

    def test_agent_nudges_on_repeated_build_failures(self):
        model = Mock()
        fail = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bash", "args": {"command": "pytest -q"}}],
            "extra": {"cost_usd": 0.0},
        }
        model.call.side_effect = [fail, fail, fail, {"role": "assistant", "content": "isolating", "extra": {"cost_usd": 0.0}}]
        bash = Mock()
        bash.name = "bash"
        bash.schema = {"type": "function", "name": "bash"}
        bash.call.return_value = {
            "exit_code": 1,
            "stdout": "===== failures =====\n1 failed",
            "stderr": "",
        }
        agent = BaseAgent(
            model=model,
            tools=[bash],
            max_early_exit_nudges=0,
            max_keep_going_nudges=0,
            max_stuck_nudges=3,
        )
        agent.max_loop_count = 10
        agent.run("fix the tests")
        nudged = any(
            "isolate" in (msg.get("content") or "").lower()
            for call in model.call.call_args_list
            for msg in call.args[0]
            if msg.get("role") == "user"
        )
        self.assertTrue(nudged)

    def test_agent_exits_on_env_ceiling(self):
        model = Mock()
        fail = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bash", "args": {"command": "apt-get install -y git"}}],
            "extra": {"cost_usd": 0.0},
        }
        model.call.side_effect = [fail, fail, fail]
        bash = Mock()
        bash.name = "bash"
        bash.schema = {"type": "function", "name": "bash"}
        bash.call.return_value = {
            "exit_code": 100,
            "stdout": "",
            "stderr": "No space left on device",
        }
        agent = BaseAgent(
            model=model,
            tools=[bash],
            max_early_exit_nudges=0,
            max_keep_going_nudges=0,
            max_stuck_nudges=4,
        )
        agent.max_loop_count = 10
        result = agent.run("install git")
        self.assertEqual(result.get("role"), "exit")
        self.assertIn("EnvCeilingExceeded", result.get("content", ""))


if __name__ == "__main__":
    unittest.main()
