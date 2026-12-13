from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable


# Context window and maximum input tokens, from the model card.
_CONTEXT_LIMITS = {
    "gpt-6-luna": (1_050_000, 922_000),
}


class OpenAIModel:
    def __init__(
        self,
        model: str = "gpt-6-luna",
        api_key: str | None = None,
        env_var: str = "OPENAI_API_KEY",
        timeout_seconds: int = 60,
        client=None,
        openai_client_factory: Callable | None = None,
        input_cost_per_million_tokens: float = 0.10,
        output_cost_per_million_tokens: float = 0.50,
        reasoning_effort: str | None = "low",
        context_window_tokens: int | None = None,
        max_input_tokens: int | None = None,
        debug: bool = False,
    ):
        self.model = model
        self.env_var = env_var
        self.api_key = api_key or os.environ.get(env_var)
        self.timeout_seconds = timeout_seconds
        self.client = client
        self.input_cost_per_million_tokens = input_cost_per_million_tokens
        self.output_cost_per_million_tokens = output_cost_per_million_tokens
        self.reasoning_effort = reasoning_effort
        self.debug = debug
        if context_window_tokens is None and max_input_tokens is None:
            context_window_tokens, max_input_tokens = _CONTEXT_LIMITS.get(model, (None, None))
        self.context_window_tokens = context_window_tokens
        self.max_input_tokens = max_input_tokens

        if self.client is None and not self.api_key:
            raise ValueError(f"{self.env_var} is required")
        if self.client is None:
            self.client = self._build_client(openai_client_factory)

    def call(self, messages: list[dict], **kwargs) -> dict:
        if self.reasoning_effort is not None and "reasoning" not in kwargs:
            kwargs["reasoning"] = {"effort": self.reasoning_effort}

        response = self.client.responses.create(
            model=self.model,
            input=self._format_input(messages),
            **kwargs,
        )

        native_tool_calls = self._extract_native_tool_calls(response)
        text = self._extract_text(response)
        message = (
            {"role": "assistant", "content": text, "tool_calls": native_tool_calls}
            if native_tool_calls
            else self._parse_message(text)
        )
        message.setdefault("role", "assistant")
        message.setdefault("content", text)
        usage = self._usage_to_dict(self._get(response, "usage", {}))
        message["extra"] = {
            "cost_usd": self._estimate_cost(usage),
            "usage": usage,
            "model": self.model,
        }
        return message

    def _extract_native_tool_calls(self, response) -> list[dict]:
        tool_calls = []
        for item in self._get(response, "output", []):
            if self._get(item, "type") != "function_call":
                continue
            args = self._get(item, "arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            tool_call = {
                "name": self._get(item, "name"),
                "args": args,
            }
            call_id = self._get(item, "call_id")
            if call_id is not None:
                tool_call["call_id"] = call_id
            tool_calls.append(tool_call)
        return tool_calls

    def _build_client(self, openai_client_factory: Callable | None):
        try:
            if openai_client_factory is None:
                from openai import OpenAI

                openai_client_factory = OpenAI
            return openai_client_factory(api_key=self.api_key, timeout=self.timeout_seconds)
        except ImportError as error:
            raise RuntimeError("OpenAI SDK is required. Install it with: pip install openai") from error

    def _extract_text(self, data) -> str:
        output_text = self._get(data, "output_text")
        if output_text is not None:
            return output_text

        parts = []
        for item in self._get(data, "output", []):
            for content in self._get(item, "content", []):
                content_type = self._get(content, "type")
                if content_type in {"output_text", "text"}:
                    parts.append(self._get(content, "text", ""))
        return "".join(parts)

    def _parse_message(self, text: str) -> dict:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = self._parse_leading_json_object(text)

        if isinstance(parsed, dict):
            return self._unwrap_nested_tool_call_message(parsed)
        return {"role": "assistant", "content": text}

    def _parse_leading_json_object(self, text: str):
        stripped = text.lstrip()
        if not stripped.startswith("{"):
            return None

        try:
            parsed, _ = json.JSONDecoder().raw_decode(stripped)
        except json.JSONDecodeError:
            return None
        return parsed

    def _unwrap_nested_tool_call_message(self, message: dict) -> dict:
        if message.get("tool_calls"):
            return message

        content = message.get("content")
        if not isinstance(content, str):
            return message

        for nested in self._iter_json_objects(content):
            if isinstance(nested, dict) and nested.get("tool_calls"):
                return nested
        return message

    def _iter_json_objects(self, text: str):
        decoder = json.JSONDecoder()
        index = 0
        while index < len(text):
            start = text.find("{", index)
            if start == -1:
                return
            try:
                parsed, end = decoder.raw_decode(text[start:])
            except json.JSONDecodeError:
                index = start + 1
                continue
            yield parsed
            index = start + end

    def _format_input(self, messages: list[dict]) -> list[dict]:
        formatted = []
        for message in messages:
            formatted_message = self._format_input_message(message)
            if isinstance(formatted_message, list):
                formatted.extend(formatted_message)
            else:
                formatted.append(formatted_message)
        return formatted

    def _format_input_message(self, message: dict) -> dict | list[dict]:
        role = message.get("role", "user")
        if role == "tool":
            if self.debug:
                self._trace_tool_content(message)
            if message.get("call_id"):
                return {
                    "type": "function_call_output",
                    "call_id": message["call_id"],
                    "output": self._dump_tool_content(message.get("content", {})),
                }
            name = message.get("name", "unknown")
            content = self._dump_tool_content(message.get("content", {}))
            return {
                "role": "user",
                "content": f"Tool result from {name}:\n{content}",
            }

        if "tool_calls" in message:
            if all(tool_call.get("call_id") for tool_call in message["tool_calls"]):
                return [
                    {
                        "type": "function_call",
                        "name": tool_call["name"],
                        "arguments": json.dumps(tool_call.get("args", {})),
                        "call_id": tool_call["call_id"],
                    }
                    for tool_call in message["tool_calls"]
                ]
            return {
                "role": "assistant",
                "content": json.dumps(
                    {
                        "role": message.get("role", "assistant"),
                        "content": message.get("content", ""),
                        "tool_calls": message["tool_calls"],
                    }
                ),
            }

        return {
            "role": role,
            "content": message.get("content", ""),
        }

    def _dump_tool_content(self, content) -> str:
        return json.dumps(self._tool_content_for_json(content), indent=2)

    def _tool_content_for_json(self, content):
        if isinstance(content, dict):
            ready = {}
            for key, value in content.items():
                if key in {"stdout", "stderr"} and value is None:
                    ready[key] = ""
                else:
                    ready[key] = self._json_value(value)
            return ready
        return self._json_value(content)

    def _json_value(self, value):
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        if isinstance(value, dict):
            return {key: self._json_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._json_value(item) for item in value]
        return value

    def _trace_tool_content(self, message: dict) -> None:
        content = message.get("content", {})
        if not isinstance(content, dict):
            kinds = type(content).__name__
            why = "tool content is not a dict, so json.dumps may fail"
        else:
            kinds = " ".join(f"{key}={type(value).__name__}" for key, value in content.items())
            if any(isinstance(value, bytes) for value in content.values()):
                why = "a field is still bytes, so json.dumps will raise"
            else:
                why = "every field is JSON-safe, so this becomes the function_call_output string"
        print(f"model tool content: {kinds}", file=sys.stderr)
        print(f"model why: {why}", file=sys.stderr)

    def _estimate_cost(self, usage: dict) -> float:
        input_tokens = usage.get("input_tokens", 0)
        output_tokens = usage.get("output_tokens", 0)
        return (
            input_tokens * self.input_cost_per_million_tokens
            + output_tokens * self.output_cost_per_million_tokens
        ) / 1_000_000

    def _usage_to_dict(self, usage) -> dict:
        if usage is None:
            return {}
        if isinstance(usage, dict):
            return usage
        if hasattr(usage, "model_dump"):
            return usage.model_dump()
        return {
            "input_tokens": getattr(usage, "input_tokens", 0),
            "output_tokens": getattr(usage, "output_tokens", 0),
        }

    def _get(self, value, key: str, default=None):
        if isinstance(value, dict):
            return value.get(key, default)
        return getattr(value, key, default)
