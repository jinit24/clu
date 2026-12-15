from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from clu.agents.base_agent import BaseAgent
from clu.agents.subagent import SubagentTool
from clu.prompts import BASE_AGENT_SYSTEM_PROMPT
from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT
from clu.context.compactor import ContextCompactor
from clu.context import Context, InMemoryContext
from clu.dotenv import load_dotenv
from clu.models import OpenAIModel
from clu.perf import describe_model, enabled, recorder, time_tool, wrap_call
from clu.tools import BashTool, MemoryTool, RepoBugMapTool, ScheduleTool
from clu.tools.web import WebFetchTool, WebSearchTool
from clu.tools.mcp import load_mcp_tools


class DemoModel:
    def call(self, messages: list[dict], **kwargs) -> dict:
        return {
            "role": "assistant",
            "content": f"Demo response. Received {len(messages)} messages.",
            "extra": {"cost_usd": 0.0},
        }


def build_model(
    model_provider: str,
    model: str,
    api_key_env_var: str = "OPENAI_API_KEY",
    debug: bool = False,
):
    if model_provider == "demo":
        model_instance = DemoModel()
    else:
        load_dotenv()
        model_kwargs: dict[str, Any] = {
            "model": model,
            "env_var": api_key_env_var,
            "debug": debug,
        }
        # Shared env knobs used by interactive, SWE-sweep, and Terminal-Bench.
        effort = os.environ.get("CLU_REASONING_EFFORT")
        if effort:
            model_kwargs["reasoning_effort"] = effort
        timeout = os.environ.get("CLU_API_TIMEOUT")
        if timeout:
            model_kwargs["timeout_seconds"] = int(timeout)
        retries = os.environ.get("CLU_MODEL_RETRIES")
        if retries:
            model_kwargs["max_retries"] = int(retries)
        retry_base = os.environ.get("CLU_MODEL_RETRY_BASE_DELAY")
        if retry_base:
            model_kwargs["retry_base_delay_sec"] = float(retry_base)
        retry_max = os.environ.get("CLU_MODEL_RETRY_MAX_DELAY")
        if retry_max:
            model_kwargs["retry_max_delay_sec"] = float(retry_max)
        model_instance = OpenAIModel(**model_kwargs)
    if not enabled():
        return model_instance
    return wrap_call(model_instance, recorder(), "model.call", describe_model)


def build_agent(
    model_provider: str,
    model: str,
    cwd: str | None,
    max_cost: float | None,
    max_loops: int,
    api_key_env_var: str = "OPENAI_API_KEY",
    schedule_root: str | None = "schedules",
    debug: bool = False,
    agent_cls: type[BaseAgent] = BaseAgent,
    enable_subagents: bool = True,
    enable_web: bool = True,
    _read_only: bool = False,
    tool_directory: str | None = None,
    context: Context | None = None,
    checkpoint_store=None,
    _worker: bool = False,
    _session_path: str | None = None,
    mcp_config: str | None = None,
    shell_tool_factory: Callable[[], Any] | None = None,
    system_prompt: str | None = None,
    compactor=None,
) -> BaseAgent:
    session_path = _session_path
    if session_path is None and context is not None:
        found = getattr(context, "path", None)
        session_path = str(found) if found else None
    if shell_tool_factory is not None:
        shell = shell_tool_factory()
    else:
        shell = BashTool(cwd=cwd, debug=debug, read_only=_read_only, session_path=session_path)
    tools = [
        shell,
        RepoBugMapTool(cwd=cwd),
    ]
    if not _read_only and not _worker:
        tools.append(MemoryTool(cwd=cwd))
    # MCP servers are explicit opt-in integrations. Read-only workers never
    # inherit external capabilities or write-capable MCP tools.
    if mcp_config and not _read_only and not _worker:
        tools.extend(load_mcp_tools(mcp_config))
    if enable_web and not _read_only:
        tools.extend([WebSearchTool(), WebFetchTool()])
    if schedule_root is not None:
        tools.append(
            ScheduleTool(
                root=schedule_root,
                cwd=cwd,
                model_provider=model_provider,
                model=model,
                max_loops=max_loops,
                max_cost=max_cost,
                api_key_env_var=api_key_env_var,
                tool_directory=tool_directory or os.environ.get("CLU_TOOLS_DIR", "~/.clu/tools"),
            )
        )
    model_instance = build_model(
        model_provider=model_provider,
        model=model,
        api_key_env_var=api_key_env_var,
        debug=debug,
    )
    if enable_subagents and not _read_only:
        def build_worker_agent() -> BaseAgent:
            # Worker shell capabilities follow the parent policy; child calls remain
            # non-recursive, bounded and in the same explicitly selected workspace.
            return build_agent(
                model_provider=model_provider,
                model=model,
                cwd=cwd,
                max_cost=max_cost * 0.25 if max_cost is not None else None,
                max_loops=min(max_loops, 5),
                api_key_env_var=api_key_env_var,
                schedule_root=None,
                debug=debug,
                enable_subagents=False,
                _worker=True,
                enable_web=enable_web,
                _read_only=_read_only,
                tool_directory=tool_directory,
                _session_path=session_path,
                shell_tool_factory=shell_tool_factory,
                system_prompt=None,  # workers always use SUBAGENT_SYSTEM_PROMPT
                compactor=None,
            )

        tools.append(
            SubagentTool(
                build_worker_agent,
                max_total_cost_usd=max_cost * 0.75 if max_cost is not None else None,
                max_child_cost_usd=max_cost * 0.25 if max_cost is not None else None,
            )
        )

    if agent_cls is BaseAgent:
        if _worker:
            prompt = SUBAGENT_SYSTEM_PROMPT
        else:
            prompt = system_prompt if system_prompt is not None else BASE_AGENT_SYSTEM_PROMPT
        prompt_kwargs = {"system_prompt": prompt}
    else:
        prompt_kwargs = {}
    agent = agent_cls(
        model=model_instance,
        tools=tools,
        max_cost=max_cost,
        compactor=compactor if compactor is not None else ContextCompactor(model_instance),
        context=context if context is not None else InMemoryContext(),
        **prompt_kwargs,
        tool_directory=tool_directory or os.environ.get("CLU_TOOLS_DIR", "~/.clu/tools"),
    )
    agent.max_loop_count = max_loops
    # Longer budgets get more harness hunt nudges; graph fill is not a stop bit.
    agent.max_early_exit_nudges = max(3, min(24, max_loops // 8 or 3))
    # Outer agent-turn retries (nested with OpenAIModel's own retries).
    agent_retries = os.environ.get("CLU_AGENT_MODEL_RETRIES")
    if agent_retries:
        agent.model_max_retries = int(agent_retries)
    retry_base = os.environ.get("CLU_AGENT_RETRY_BASE_DELAY")
    if retry_base:
        agent.model_retry_base_delay_sec = float(retry_base)
    retry_max = os.environ.get("CLU_AGENT_RETRY_MAX_DELAY")
    if retry_max:
        agent.model_retry_max_delay_sec = float(retry_max)
    if checkpoint_store is not None:
        agent.checkpoint_store = checkpoint_store
    if enabled():
        log = recorder()
        agent.tool_registry.around_call = lambda name, args, fn, log=log: time_tool(log, name, args, fn)
    return agent
