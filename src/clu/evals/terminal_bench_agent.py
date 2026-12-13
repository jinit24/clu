"""Harbor adapter to evaluate Clu's native tool-using agent on Terminal-Bench."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from harbor.agents.base import BaseAgent as HarborAgent

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))


class CluTerminalBenchAgent(HarborAgent):
    """Use Clu's OpenAI model and agent loop, backed by Harbor's task terminal."""

    @staticmethod
    def name() -> str:
        return "clu-terminal-bench"

    def version(self) -> str:
        return "1.0"

    async def setup(self, environment) -> None:
        return None

    async def run(self, instruction: str, environment, context) -> None:
        from clu.agents.base_agent import BaseAgent
        from clu.models.openai import OpenAIModel
        from clu.tools.bash import BashTool

        loop = asyncio.get_running_loop()

        class HarborShell:
            """Clu-compatible shell tool that executes inside the Harbor sandbox."""
            name = "bash"

            def __init__(self):
                self.schema = BashTool(cwd="/app").schema
                self.schema["description"] = "Run a shell command in this Terminal-Bench task workspace."

            def call(self, args: dict) -> dict:
                future = asyncio.run_coroutine_threadsafe(
                    environment.exec(args["command"], timeout_sec=180, cwd="/app"), loop
                )
                result = future.result(timeout=190)
                return {
                    "command": args["command"],
                    "exit_code": result.return_code,
                    "stdout": result.stdout or "",
                    "stderr": result.stderr or "",
                    "timed_out": False,
                    "truncated": False,
                }

        model_name = os.getenv("CLU_MODEL", os.getenv("TBENCH_MODEL", "gpt-6-luna"))
        model = OpenAIModel(model=model_name)
        agent = BaseAgent(
            model=model,
            tools=[HarborShell()],
            max_cost=float(os.getenv("CLU_MAX_COST", "5")),
        )
        agent.max_loop_count = int(os.getenv("CLU_MAX_LOOPS", "100"))
        result = await asyncio.to_thread(agent.run, instruction)
        context.cost_usd = agent.cost_usd
        usage = [message.get("extra", {}).get("usage", {}) for message in agent.context.messages()]
        context.n_input_tokens = sum(entry.get("input_tokens", 0) for entry in usage)
        context.n_cache_tokens = sum(entry.get("input_tokens_details", {}).get("cached_tokens", 0) for entry in usage)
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
