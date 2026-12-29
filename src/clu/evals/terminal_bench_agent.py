"""Harbor adapter to evaluate Clu's native tool-using agent on Terminal-Bench."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))

# Prefer task workspace dirs Harbor commonly uses; None means omit cwd (container WORKDIR).
_WORKDIR_CANDIDATES: tuple[str | None, ...] = ("/app", "/home/user", "/root", "/", None)

_CHDIR_FAILURE_MARKERS = (
    "chdir to cwd",
    'cwd ("',
    "set in config.json failed",
)


def _combined_output(result) -> str:
    return f"{getattr(result, 'stdout', '') or ''}{getattr(result, 'stderr', '') or ''}"


def is_chdir_failure(result) -> bool:
    """True when docker/Harbor rejected the requested working directory."""
    text = _combined_output(result).lower()
    if any(marker in text for marker in _CHDIR_FAILURE_MARKERS):
        return True
    # OCI often surfaces missing cwd as exit 127 with the path in stdout.
    return int(getattr(result, "return_code", 0) or 0) == 127 and "cwd" in text


def _exec_kwargs(cwd: str | None) -> dict:
    return {} if cwd is None else {"cwd": cwd}


async def resolve_harbor_workdir(environment) -> str | None:
    """Pick a cwd that Harbor can chdir into, or None to use the container WORKDIR."""
    for candidate in _WORKDIR_CANDIDATES:
        try:
            result = await environment.exec(
                "true",
                timeout_sec=15,
                **_exec_kwargs(candidate),
            )
        except Exception:
            continue
        code = getattr(result, "return_code", None)
        if code is None or int(code) != 0:
            continue
        if is_chdir_failure(result):
            continue
        return candidate
    return None


def build_harbor_shell(
    environment,
    loop: asyncio.AbstractEventLoop,
    workdir: str | None = "/app",
    *,
    workspace_label: str = "Terminal-Bench",
):
    """Shell tool that executes inside the Harbor sandbox (same schema as BashTool).

    Parent and workers share one lock so concurrent agents cannot race mutating
    commands in the same container. ``read_only=True`` rejects mutating commands
    (used for adversarial skeptics).
    """
    import threading

    from clu.tools.bash import BashTool, _looks_mutating

    shared_lock = threading.RLock()
    sealed = threading.Event()

    def drain():
        with shared_lock:
            pass

    class HarborShell:
        name = "bash"

        @staticmethod
        async def seal() -> None:
            """Reject later commands and wait for an in-flight command to return."""
            sealed.set()
            # An active call uses this event loop to reach Harbor.
            await asyncio.to_thread(drain)

        def __init__(self, read_only: bool = False):
            # Schema cwd is documentation only; actual exec uses ``self._workdir``.
            schema_cwd = workdir if workdir is not None else "/"
            self.schema = BashTool(cwd=schema_cwd, read_only=read_only).schema
            self.schema["description"] = (
                f"Run a shell command in this {workspace_label} task workspace."
                + (" Read-only: mutating commands are blocked." if read_only else "")
            )
            self._workdir = workdir
            self.read_only = bool(read_only)
            self._lock = shared_lock

        def call(self, args: dict) -> dict:
            command = args["command"]
            if self.read_only and _looks_mutating(command):
                return {
                    "command": command,
                    "exit_code": 1,
                    "stdout": "",
                    "stderr": (
                        "Read-only shell: mutating commands are blocked for this "
                        "worker. Use inspection/verification commands only."
                    ),
                    "timed_out": False,
                    "truncated": False,
                }
            try:
                with self._lock:
                    if sealed.is_set():
                        return {
                            "command": command,
                            "exit_code": 1,
                            "stdout": "",
                            "stderr": "The trial shell closed for patch collection.",
                            "timed_out": False,
                            "truncated": False,
                        }
                    result = self._exec(command, self._workdir)
                    if is_chdir_failure(result):
                        # Task images are not always rooted at /app; fall back once.
                        for candidate in _WORKDIR_CANDIDATES:
                            if candidate == self._workdir:
                                continue
                            retry = self._exec(command, candidate)
                            if not is_chdir_failure(retry):
                                self._workdir = candidate
                                result = retry
                                break
                return {
                    "command": command,
                    "exit_code": result.return_code,
                    "stdout": result.stdout or "",
                    "stderr": result.stderr or "",
                    "timed_out": bool(getattr(result, "timed_out", False)),
                    "truncated": False,
                }
            except Exception as error:
                # Surface bridge failures as tool output so the agent can retry.
                return {
                    "command": command,
                    "exit_code": 1,
                    "stdout": "",
                    "stderr": f"Harbor shell execution failed: {type(error).__name__}: {error}",
                    "timed_out": False,
                    "truncated": False,
                }

        def _exec(self, command: str, cwd: str | None):
            future = asyncio.run_coroutine_threadsafe(
                environment.exec(command, timeout_sec=180, **_exec_kwargs(cwd)),
                loop,
            )
            return future.result(timeout=190)

    return HarborShell


def build_terminal_bench_clu_agent(
    *,
    shell_tool_factory,
    model_provider: str = "openai",
    cwd: str | None = "/app",
):
    """Build the TB Clu agent via the same factory as interactive / SWE-sweep."""
    from clu.context.compactor import ContextCompactor
    from clu.evals.terminal_bench_prompts import TERMINAL_BENCH_SYSTEM_PROMPT
    from clu.run.factory import build_agent

    model_name = os.getenv("CLU_MODEL", os.getenv("TBENCH_MODEL", "gpt-6-luna"))
    max_cost = float(os.getenv("CLU_MAX_COST", "5"))
    max_loops = int(os.getenv("CLU_MAX_LOOPS", "100"))
    adversarial_pairs = os.getenv("CLU_TB_ADVERSARIAL_PAIRS", "0") not in {"0", "false", "False"}
    agent = build_agent(
        model_provider=model_provider,
        model=model_name,
        cwd=cwd if cwd is not None else "/",
        max_cost=max_cost,
        max_loops=max_loops,
        schedule_root=None,
        enable_subagents=os.getenv("CLU_TB_ENABLE_SUBAGENTS", "1") not in {"0", "false", "False"},
        enable_web=False,  # fairplay: no out-of-band web
        shell_tool_factory=shell_tool_factory,
        system_prompt=TERMINAL_BENCH_SYSTEM_PROMPT,
        adversarial_pairs=adversarial_pairs,
    )
    # Time-boxed TB runs must not burn loops waiting for a mailbox ritual.
    require_consensus = os.getenv("CLU_TB_REQUIRE_PAIR_CONSENSUS", "0") not in {
        "0",
        "false",
        "False",
    }
    agent.adversarial_require_consensus = bool(adversarial_pairs and require_consensus)
    # Policy/safety blocks are common on TB security/biology tasks; allow more rephrases.
    agent.max_error_recovery_nudges = int(os.getenv("CLU_TB_ERROR_RECOVERY_NUDGES", "8"))
    agent.max_model_error_nudges = agent.max_error_recovery_nudges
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
        return "1.4"

    async def setup(self, environment) -> None:
        return None

    async def run(self, instruction: str, environment, context) -> None:
        from clu.evals.terminal_bench_prompts import prepare_terminal_bench_task

        loop = asyncio.get_running_loop()
        workdir = await resolve_harbor_workdir(environment)
        HarborShell = build_harbor_shell(environment, loop, workdir=workdir)
        agent = build_terminal_bench_clu_agent(
            shell_tool_factory=HarborShell,
            cwd=workdir if workdir is not None else "/",
        )
        # Keep the canonical task text intact: benchmark task prompts are part of
        # the evaluated input and should not be rewritten by the adapter.
        wrapped = prepare_terminal_bench_task(instruction)
        result = None
        try:
            result = await asyncio.to_thread(agent.run, wrapped)
        finally:
            # Persist partial trajectory when Harbor times out / cancels the trial.
            self._record_run_metadata(context, agent, result)

    def _record_run_metadata(self, context, agent, result, *, model_name=None) -> None:
        if model_name is None:
            model_name = os.getenv("CLU_MODEL", os.getenv("TBENCH_MODEL", "gpt-6-luna"))
        context.cost_usd = getattr(agent, "cost_usd", 0.0) or 0.0
        messages = []
        try:
            messages = agent.context.messages()
        except Exception:
            messages = []
        usage = [message.get("extra", {}).get("usage", {}) for message in messages]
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
        if result is not None:
            context.metadata["clu_result"] = json.dumps(result, default=str)
        else:
            context.metadata["clu_result"] = json.dumps(
                {
                    "role": "exit",
                    "content": "Agent run interrupted before completion (timeout or cancel).",
                    "partial": True,
                }
            )
        context.metadata["clu_tool_calls"] = getattr(agent, "tool_call_history", [])
        context.metadata["clu_tools"] = sorted(getattr(agent, "tools", {}).keys())
