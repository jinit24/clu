from __future__ import annotations

from clu.agents.base_agent import BaseAgent
from clu.models import OpenAIModel
from clu.tools import BashTool


class DemoModel:
    def call(self, messages: list[dict], **kwargs) -> dict:
        return {
            "role": "assistant",
            "content": f"Demo response. Received {len(messages)} messages.",
            "extra": {"cost_usd": 0.0},
        }


def build_model(model_provider: str, model: str, api_key_env_var: str = "OPENAI_API_KEY"):
    if model_provider == "demo":
        return DemoModel()
    return OpenAIModel(model=model, env_var=api_key_env_var)


def build_agent(
    model_provider: str,
    model: str,
    cwd: str | None,
    max_cost: float,
    max_loops: int,
    api_key_env_var: str = "OPENAI_API_KEY",
) -> BaseAgent:
    agent = BaseAgent(
        model=build_model(
            model_provider=model_provider,
            model=model,
            api_key_env_var=api_key_env_var,
        ),
        tools=[BashTool(cwd=cwd)],
        max_cost=max_cost,
    )
    agent.max_loop_count = max_loops
    return agent
