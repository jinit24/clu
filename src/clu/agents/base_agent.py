from __future__ import annotations

import logging

from clu import Context, Model, Tool
from clu.context import InMemoryContext
from clu.prompts import BASE_AGENT_SYSTEM_PROMPT
from clu.tools.registry import ToolRegistry


class BaseAgent:
    def __init__(
        self,
        model: Model,
        tools: list[Tool],
        max_cost: float = 1.0,
        context: Context | None = None,
        compactor=None,
        system_prompt: str = BASE_AGENT_SYSTEM_PROMPT,
        tool_directory: str | None = None,
    ):
        self.model = model
        self.tool_registry = ToolRegistry(tools, directory=tool_directory)
        # Compatibility for callers that decorate or inspect the built-in tools.
        self.tools = self.tool_registry._tools
        self.context: Context = context if context is not None else InMemoryContext()
        self.system_prompt = system_prompt
        self.compactor = compactor
        self.tool_call_history: list[dict] = []
        self.logger = logging.getLogger("agent")
        self.cost_usd = 0.0
        self.max_cost_usd = max_cost
        self.loop_count = 0
        self.max_loop_count = 5

    def add_to_context(self, *messages: dict) -> list[dict]:
        self.logger.debug(messages)  # set log level to debug to see
        self.context.add(*messages)
        return list(messages)

    def run(self, task: str = "") -> dict:
        self.context.clear()
        self.tool_call_history = []
        self.loop_count = 0
        self.add_to_context(
            {
                "role": "system",
                "content": self.system_prompt,
            },
            {"role": "user", "content": task},
        )

        result: dict | list[dict] = {}
        while self.loop_count < self.max_loop_count:
            if self.cost_usd >= self.max_cost_usd:
                return {"role": "exit", "content": "CostLimitExceeded", "cost_usd": self.cost_usd}
            result = self.step()
            if isinstance(result, dict):
                return result
        return {"role": "exit", "content": "MaxLoopCountExceeded", "result": result}

    def step(self) -> dict | list[dict]:
        """Query the LM, execute actions."""
        model_call_response = self.query()
        if model_call_response.get("tool_calls"):
            return self.execute_tool_calls(model_call_response)
        return model_call_response

    def query(self) -> dict:
        """Query the model and return model messages. Override to add hooks."""
        self.loop_count += 1
        kwargs = {}
        tool_schemas = self.tool_schemas()
        if tool_schemas:
            kwargs["tools"] = tool_schemas
        messages = self.context.messages()
        if self.compactor is not None:
            messages = self.compactor.compact(messages)
            self.cost_usd += self.compactor.cost_usd
        message = self.model.call(messages, **kwargs)
        self.cost_usd += message.get("extra", {}).get("cost_usd", 0.0)
        self.add_to_context(message)
        return message

    def tool_schemas(self) -> list[dict]:
        """Return native model tool schemas exposed by configured tools."""
        return self.tool_registry.schemas()

    def execute_tool_calls(self, model_call_response: dict) -> list[dict]:
        """Execute tool calls requested by the model and add results to context."""
        results = []
        for tool_call in model_call_response.get("tool_calls", []):
            name = tool_call["name"]
            args = tool_call.get("args", {})
            content = self.tool_registry.call(name, args)
            # Child model spend is returned by SubagentTool and counts against
            # the orchestrator's budget, not just the child's local budget.
            if name == "subagent" and isinstance(content, dict):
                self.cost_usd += float(content.get("cost_usd", 0.0) or 0.0)
            result = {"role": "tool", "name": name, "content": content}
            history_entry = {"name": name, "args": args, "content": content}
            if "call_id" in tool_call:
                result["call_id"] = tool_call["call_id"]
                history_entry["call_id"] = tool_call["call_id"]
            self.tool_call_history.append(history_entry)
            results.append(result)

        self.add_to_context(*results)
        return results
