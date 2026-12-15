"""Harbor adapter to evaluate Clu's native tool-using agent on Terminal-Bench."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))


def build_harbor_shell(environment, loop: asyncio.AbstractEventLoop):
    """Shell tool that executes inside the Harbor sandbox (same schema as BashTool)."""
    from clu.tools.bash import BashTool

    class HarborShell:
        name = "bash"

        def __init__(self):
            self.schema = BashTool(cwd="/app").schema
            self.schema["description"] = (
                "Run a shell command in this Terminal-Bench task workspace."
            )

        def call(self, args: dict) -> dict:
            try:
                future = asyncio.run_coroutine_threadsafe(
                    environment.exec(args["command"], timeout_sec=180, cwd="/app"),
                    loop,
                )
                result = future.result(timeout=190)
                return {
                    "command": args["command"],
                    "exit_code": result.return_code,
                    "stdout": result.stdout or "",
                    "stderr": result.stderr or "",
                    "timed_out": bool(getattr(result, "timed_out", False)),
                    "truncated": False,
                }
            except Exception as error:
                # Surface bridge failures as tool output so the agent can retry.
                return {
                    "command": args["command"],
                    "exit_code": 1,
                    "stdout": "",
                    "stderr": f"Harbor shell execution failed: {type(error).__name__}: {error}",
                    "timed_out": False,
                    "truncated": False,
                }

    return HarborShell


def build_terminal_bench_clu_agent(*, shell_tool_factory, model_provider: str = "openai"):
    """Build the TB Clu agent via the same factory as interactive / SWE-sweep."""
    from clu.context.compactor import ContextCompactor
    from clu.evals.terminal_bench_prompts import TERMINAL_BENCH_SYSTEM_PROMPT
    from clu.run.factory import build_agent

    model_name = os.getenv("CLU_MODEL", os.getenv("TBENCH_MODEL", "gpt-6-luna"))
    max_cost = float(os.getenv("CLU_MAX_COST", "5"))
    max_loops = int(os.getenv("CLU_MAX_LOOPS", "100"))
    agent = build_agent(
        model_provider=model_provider,
        model=model_name,
        cwd="/app",
        max_cost=max_cost,
        max_loops=max_loops,
        schedule_root=None,
        enable_subagents=os.getenv("CLU_TB_ENABLE_SUBAGENTS", "1") not in {"0", "false", "False"},
        enable_web=False,  # fairplay: no out-of-band web
        shell_tool_factory=shell_tool_factory,
        system_prompt=TERMINAL_BENCH_SYSTEM_PROMPT,
    )
    # Compactor pins the original task and clears old bash dumps on long trials.
    agent.compactor = ContextCompactor(
        agent.model,
        tool_results_to_keep=int(os.getenv("CLU_TB_TOOL_RESULTS_KEEP", "3")),
        recent_turns_to_keep=int(os.getenv("CLU_TB_RECENT_TURNS_KEEP", "6")),
        recent_user_messages_to_keep=int(os.getenv("CLU_TB_RECENT_USER_KEEP", "2")),
    )
    return agent


try:
    from harbor.agents.base import BaseAgent as HarborAgent
except ImportError:  # unit tests import builders without Harbor installed
    HarborAgent = object  # type: ignore[misc, assignment]


class CluTerminalBenchAgent(HarborAgent):
    """Use Clu's shared agent factory, backed by Harbor's task terminal."""

    @staticmethod
    def name() -> str:
        return "clu-terminal-bench"

    def version(self) -> str:
        return "1.3"

    async def setup(self, environment) -> None:
        return None

    async def run(self, instruction: str, environment, context) -> None:
        from clu.evals.terminal_bench_prompts import prepare_terminal_bench_task

        loop = asyncio.get_running_loop()
        HarborShell = build_harbor_shell(environment, loop)
        agent = build_terminal_bench_clu_agent(shell_tool_factory=HarborShell)
        # Keep the canonical task text intact: benchmark task prompts are part of
        # the evaluated input and should not be rewritten by the adapter.
        wrapped = prepare_terminal_bench_task(instruction)
        result = await asyncio.to_thread(agent.run, wrapped)
        model_name = os.getenv("CLU_MODEL", os.getenv("TBENCH_MODEL", "gpt-6-luna"))
        context.cost_usd = agent.cost_usd
        usage = [message.get("extra", {}).get("usage", {}) for message in agent.context.messages()]
        context.n_input_tokens = sum(entry.get("input_tokens", 0) for entry in usage)
        context.n_cache_tokens = sum(
            entry.get("input_tokens_details", {}).get("cached_tokens", 0) for entry in usage
        )
        context.n_output_tokens = sum(entry.get("output_tokens", 0) for entry in usage)
        context.model_usage = {
            model_name: {
                "n_input_tokens": context.n_input_tokens,
                "n_cache_tokens": context.n_cache_tokens,
                "n_output_tokens": context.n_output_tokens,
                "cost_usd": context.cost_usd,
            }
        }
        context.metadata = context.metadata or {}
        context.metadata["clu_result"] = json.dumps(result, default=str)
        context.metadata["clu_tool_calls"] = agent.tool_call_history
        context.metadata["clu_tools"] = sorted(agent.tools.keys())
