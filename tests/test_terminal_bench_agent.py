import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from clu.evals.terminal_bench_agent import (
    CluTerminalBenchAgent,
    build_harbor_shell,
    build_terminal_bench_clu_agent,
    is_chdir_failure,
    resolve_harbor_workdir,
)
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

    def __init__(self, read_only: bool = False):
        self.read_only = bool(read_only)

    def call(self, args):
        return {"ok": True, "args": args, "read_only": self.read_only}


class _FakeExecResult:
    def __init__(self, return_code=0, stdout="", stderr="", timed_out=False):
        self.return_code = return_code
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out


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
                    "CLU_TB_ADVERSARIAL_PAIRS": "0",
                    "CLU_TOOLS_DIR": str(Path(directory) / "tools"),
                },
                clear=False,
            ):
                agent = build_terminal_bench_clu_agent(
                    shell_tool_factory=FakeShell,
                    model_provider="demo",
                )

        self.assertEqual(agent.system_prompt, TERMINAL_BENCH_SYSTEM_PROMPT)
        self.assertFalse(agent.adversarial_pairs)
        self.assertIn("subagent", agent.tools)
        self.assertIn("bash", agent.tools)
        self.assertIsInstance(agent.tools["bash"], FakeShell)
        self.assertNotIn("web_search", agent.tools)
        self.assertEqual(agent.max_loop_count, 7)
        self.assertEqual(agent.max_error_recovery_nudges, 8)

        child = agent.tools["subagent"].agent_factory()
        self.assertIn(SUBAGENT_SYSTEM_PROMPT, child.system_prompt)
        self.assertIn("shared mailbox", child.tools["mailbox"].schema["description"])
        self.assertIsInstance(child.tools["bash"], FakeShell)
        self.assertNotIn("subagent", child.tools)

    def test_adversarial_pairs_opt_in_via_env(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(
                "os.environ",
                {
                    "CLU_MODEL": "demo-model",
                    "CLU_TB_ADVERSARIAL_PAIRS": "1",
                    "CLU_TB_ENABLE_SUBAGENTS": "1",
                    "CLU_TOOLS_DIR": str(Path(directory) / "tools"),
                },
                clear=False,
            ):
                agent = build_terminal_bench_clu_agent(
                    shell_tool_factory=FakeShell,
                    model_provider="demo",
                )
        self.assertTrue(agent.adversarial_pairs)
        self.assertFalse(agent.adversarial_require_consensus)
        self.assertIn(TERMINAL_BENCH_SYSTEM_PROMPT, agent.system_prompt)
        self.assertIn("Adversarial pair mode", agent.system_prompt)
        self.assertIn("start_pair", agent.tools["subagent"].schema["parameters"]["properties"]["action"]["enum"])
        challenger = agent.tools["subagent"].agent_factory("c1", role="challenger")
        self.assertIn("challenger", challenger.system_prompt.lower())
        self.assertGreaterEqual(challenger.max_loop_count, 20)
        skeptic = agent.tools["subagent"].agent_factory("s1", role="skeptic")
        self.assertTrue(getattr(skeptic.tools["bash"], "read_only", False))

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

    def test_error_recovery_nudges_overridable(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(
                "os.environ",
                {
                    "CLU_MODEL": "demo-model",
                    "CLU_TB_ERROR_RECOVERY_NUDGES": "12",
                    "CLU_TOOLS_DIR": str(Path(directory) / "tools"),
                },
                clear=False,
            ):
                agent = build_terminal_bench_clu_agent(
                    shell_tool_factory=FakeShell,
                    model_provider="demo",
                )
        self.assertEqual(agent.max_error_recovery_nudges, 12)


class HarborWorkdirTest(unittest.TestCase):
    def test_sealing_shell_lets_an_active_worker_finish_and_rejects_later_commands(self):
        async def check():
            started = asyncio.Event()
            release = asyncio.Event()
            calls = []

            async def execute(command, **kwargs):
                calls.append(command)
                started.set()
                await release.wait()
                return _FakeExecResult()

            shell_type = build_harbor_shell(
                SimpleNamespace(exec=execute), asyncio.get_running_loop(), workdir="/repo"
            )
            worker, parent = shell_type(), shell_type()
            active = asyncio.create_task(asyncio.to_thread(worker.call, {"command": "active"}))
            try:
                await asyncio.wait_for(started.wait(), timeout=2)
                sealing = asyncio.create_task(shell_type.seal())
                await asyncio.sleep(0)
                self.assertFalse(sealing.done())
            finally:
                release.set()
                await asyncio.wait_for(active, timeout=2)
            await asyncio.wait_for(sealing, timeout=2)
            late = await asyncio.to_thread(parent.call, {"command": "late"})
            self.assertEqual(late["exit_code"], 1)
            self.assertEqual(calls, ["active"])

        asyncio.run(check())

    def test_is_chdir_failure_detects_oci_message(self):
        result = _FakeExecResult(
            return_code=127,
            stdout=(
                'OCI runtime exec failed: unable to start container process: '
                'chdir to cwd ("/app") set in config.json failed: no such file or directory\r\n'
            ),
        )
        self.assertTrue(is_chdir_failure(result))
        self.assertFalse(is_chdir_failure(_FakeExecResult(return_code=1, stdout="ls: missing")))

    def test_resolve_harbor_workdir_skips_missing_app(self):
        class Env:
            def __init__(self):
                self.calls = []

            async def exec(self, command, timeout_sec=15, cwd=None):
                self.calls.append(cwd)
                if cwd == "/app":
                    return _FakeExecResult(
                        return_code=127,
                        stdout='chdir to cwd ("/app") set in config.json failed: no such file',
                    )
                if cwd == "/":
                    return _FakeExecResult(return_code=0, stdout="")
                return _FakeExecResult(return_code=127, stdout='chdir to cwd failed')

        env = Env()
        workdir = asyncio.run(resolve_harbor_workdir(env))
        self.assertEqual(workdir, "/")
        self.assertIn("/app", env.calls)

    def test_harbor_shell_retries_without_broken_app_cwd(self):
        class Env:
            def __init__(self):
                self.calls = []

            async def exec(self, command, timeout_sec=180, cwd=None):
                self.calls.append(cwd)
                if cwd == "/app":
                    return _FakeExecResult(
                        return_code=127,
                        stdout='chdir to cwd ("/app") set in config.json failed: no such file',
                    )
                if cwd == "/":
                    return _FakeExecResult(return_code=0, stdout="ok\n", stderr="")
                return _FakeExecResult(
                    return_code=127,
                    stdout=f'chdir to cwd ("{cwd}") set in config.json failed: no such file',
                )

        loop = asyncio.new_event_loop()
        thread = threading.Thread(target=loop.run_forever, daemon=True)
        thread.start()
        try:
            shell_cls = build_harbor_shell(Env(), loop, workdir="/app")
            shell = shell_cls()
            out = shell.call({"command": "pwd"})
        finally:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=2)
            loop.close()

        self.assertEqual(out["exit_code"], 0)
        self.assertEqual(out["stdout"], "ok\n")
        self.assertEqual(shell._workdir, "/")

    def test_harbor_shell_read_only_blocks_mutating_and_shares_lock(self):
        class Env:
            def __init__(self):
                self.calls = []

            async def exec(self, command, timeout_sec=180, cwd=None):
                self.calls.append(command)
                return _FakeExecResult(return_code=0, stdout="ok\n")

        loop = asyncio.new_event_loop()
        thread = threading.Thread(target=loop.run_forever, daemon=True)
        thread.start()
        try:
            shell_cls = build_harbor_shell(Env(), loop, workdir="/")
            parent = shell_cls()
            skeptic = shell_cls(read_only=True)
            blocked = skeptic.call({"command": "rm -rf /tmp/x"})
            allowed = skeptic.call({"command": "ls /tmp"})
            parent_ok = parent.call({"command": "touch /tmp/y"})
        finally:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=2)
            loop.close()

        self.assertEqual(blocked["exit_code"], 1)
        self.assertIn("Read-only", blocked["stderr"])
        self.assertEqual(allowed["exit_code"], 0)
        self.assertEqual(parent_ok["exit_code"], 0)
        self.assertIs(parent._lock, skeptic._lock)


class MetadataPersistenceTest(unittest.TestCase):
    def test_records_partial_metadata_when_result_missing(self):
        agent = SimpleNamespace(
            cost_usd=0.5,
            context=SimpleNamespace(messages=lambda: []),
            tool_call_history=[{"name": "bash", "args": {"command": "ls"}}],
            tools={"bash": object(), "subagent": object()},
        )
        context = SimpleNamespace(
            cost_usd=None,
            n_input_tokens=None,
            n_cache_tokens=None,
            n_output_tokens=None,
            model_usage=None,
            metadata=None,
        )
        CluTerminalBenchAgent()._record_run_metadata(context, agent, None)
        self.assertEqual(context.cost_usd, 0.5)
        self.assertIn("partial", context.metadata["clu_result"])
        self.assertEqual(len(context.metadata["clu_tool_calls"]), 1)
        self.assertEqual(context.metadata["clu_tools"], ["bash", "subagent"])


if __name__ == "__main__":
    unittest.main()
