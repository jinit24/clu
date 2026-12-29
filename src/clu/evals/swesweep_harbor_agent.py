"""Clu agent for official SWE-sweep tasks run directly with Harbor."""

from __future__ import annotations

import asyncio
from tempfile import TemporaryDirectory

from clu.evals.terminal_bench_agent import CluTerminalBenchAgent, build_harbor_shell
from clu.run.factory import build_agent


MODEL = "gpt-6.2-sol"
AUDIT_GUIDANCE = (
    "Work on ordinary functionality and API correctness. Skip vulnerability "
    "hunting, exploit reproduction, research on weaknesses in cryptographic "
    "protections, and mathematics that advances such research. Use only the "
    "working snapshot. Do not modify existing tests. For independent areas, "
    "delegate distinct investigations and combine verified changes. Derive "
    "expected results from public contracts in this checkout, reproduce the "
    "mismatch with an executable example, and run it again after fixing it. "
    "Run focused and broader visible regression tests when practical. Put "
    "scratch files outside the checkout."
)


class CluSweSweepAgent(CluTerminalBenchAgent):
    """Run Clu in the official task environment and leave grading to Harbor."""

    @staticmethod
    def name() -> str:
        return "clu-swe-sweep"

    def version(self) -> str:
        return "0.2"

    async def run(self, instruction, environment, context) -> None:
        checkout = await environment.exec("git rev-parse --show-toplevel", timeout_sec=20)
        cwd = (checkout.stdout or "").strip()
        if checkout.return_code != 0 or not cwd.startswith("/"):
            raise RuntimeError("SWE-sweep task working directory is not in a Git checkout")
        shell_factory = build_harbor_shell(
            environment, asyncio.get_running_loop(), workdir=cwd, workspace_label="SWE-sweep"
        )
        # Parent and workers must not load host-installed tools. Removing the
        # memory tool also disables automatic user/project memory injection.
        with TemporaryDirectory(prefix="clu-sweep-tools-") as empty_tools:
            agent = build_agent(
                model_provider="openai",
                model=MODEL,
                cwd=cwd,
                max_cost=0.35,
                max_loops=75,
                max_time_seconds=360,
                subagent_max_loops=20,
                enable_subagents=True,
                enable_mailbox=True,
                enable_web=False,
                schedule_root=None,
                shell_tool_factory=shell_factory,
                tool_directory=empty_tools,
            )
            agent.tool_registry.unregister("memory")
            result = None
            try:
                result = await asyncio.to_thread(agent.run, instruction + "\n\n" + AUDIT_GUIDANCE)
            finally:
                await shell_factory.seal()
                self._record_run_metadata(context, agent, result, model_name=MODEL)
