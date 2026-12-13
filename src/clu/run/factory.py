from __future__ import annotations

import os
from clu.agents.base_agent import BaseAgent
from clu.agents.subagent import SubagentTool
from clu.prompts.research_agent import RESEARCH_AGENT_SYSTEM_PROMPT, WORKER_AGENT_SYSTEM_PROMPT
from clu.context.compactor import ContextCompactor
from clu.context import Context, InMemoryContext
from clu.dotenv import load_dotenv
from clu.models import OpenAIModel
from clu.tools import BashTool, ScheduleTool
from clu.tools.web import WebFetchTool, WebSearchTool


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
        return DemoModel()
    load_dotenv()
    return OpenAIModel(model=model, env_var=api_key_env_var, debug=debug)


def build_agent(
    model_provider: str,
    model: str,
    cwd: str | None,
    max_cost: float,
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
) -> BaseAgent:
    tools = [BashTool(cwd=cwd, debug=debug, read_only=_read_only)]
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
                max_cost=max_cost * 0.25,
                max_loops=min(max_loops, 5),
                api_key_env_var=api_key_env_var,
                schedule_root=None,
                debug=debug,
                enable_subagents=False,
                enable_web=enable_web,
                _read_only=_read_only,
                tool_directory=tool_directory,
            )

        tools.append(
            SubagentTool(
                build_worker_agent,
                max_children=50,
                max_total_cost_usd=max_cost * 0.75,
                max_child_cost_usd=max_cost * 0.25,
            )
        )

    agent = agent_cls(
        model=model_instance,
        tools=tools,
        max_cost=max_cost,
        compactor=ContextCompactor(model_instance),
        context=context if context is not None else InMemoryContext(),
        **({"system_prompt": WORKER_AGENT_SYSTEM_PROMPT} if enable_subagents and agent_cls is BaseAgent else ({"system_prompt": RESEARCH_AGENT_SYSTEM_PROMPT} if _read_only and agent_cls is BaseAgent else {})),
        tool_directory=tool_directory or os.environ.get("CLU_TOOLS_DIR", "~/.clu/tools"),
    )
    agent.max_loop_count = max_loops
    return agent
