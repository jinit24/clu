from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
from collections.abc import Callable

from clu.resilience import call_with_retries, is_transient_error


def _emit_status(on_status, text, last_status):
    if not isinstance(text, str) or not text.strip() or text.strip() == last_status:
        return last_status
    cleaned = text.strip()
    on_status(cleaned)
    return cleaned


# Context window and maximum input tokens, from the model card.
_CONTEXT_LIMITS = {
    "gpt-6-luna": (1_050_000, 922_000),
}


_STREAM_END = object()
# Keep the final-response fallback available for SDK streams that do not emit completion.
_STREAM_FINAL = object()


def _iter_stream(create_stream, cancel_event):
    """Read a blocking SDK stream in a daemon thread so user input can cancel it."""
    events: queue.Queue = queue.Queue()

    active = []
    abandoned = threading.Event()

    def close_stream(stream):
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    def read_stream():
        try:
            stream = create_stream()
            active.append(stream)
            if abandoned.is_set() or cancel_event.is_set():
                close_stream(stream)
                return
            for event in stream:
                events.put((event, None))
            if not cancel_event.is_set() and hasattr(stream, "get_final_response"):
                events.put(({"type": _STREAM_FINAL, "stream": stream}, None))
        except BaseException as error:
            events.put((None, error))
        finally:
            events.put((_STREAM_END, None))

    reader = threading.Thread(target=read_stream, name="clu-model-stream", daemon=True)
    reader.start()
    while True:
        if cancel_event.is_set():
            abandoned.set()
            if active:
                close_stream(active[0])
            raise InterruptedError("Model request interrupted by user")
        try:
            event, error = events.get(timeout=0.05)
        except queue.Empty:
            continue
        if error is not None:
            raise error
        if event is _STREAM_END:
            return
        yield event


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
        reasoning_effort: str | None = "high",
        context_window_tokens: int | None = None,
        max_input_tokens: int | None = None,
        max_retries: int = 5,
        retry_base_delay_sec: float = 1.0,
        retry_max_delay_sec: float = 60.0,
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
        self.max_retries = max_retries
        self.retry_base_delay_sec = retry_base_delay_sec
        self.retry_max_delay_sec = retry_max_delay_sec
        self.debug = debug
        if context_window_tokens is None and max_input_tokens is None:
            context_window_tokens, max_input_tokens = _CONTEXT_LIMITS.get(model, (None, None))
        self.context_window_tokens = context_window_tokens
        self.max_input_tokens = max_input_tokens

        if self.client is None and not self.api_key:
            raise ValueError(f"{self.env_var} is required")
        if self.client is None:
            self.client = self._build_client(openai_client_factory)

    @property
    def model(self) -> str:
        return self._model

    @model.setter
    def model(self, name: str) -> None:
        if re.search(r"(?<![a-z0-9])astra(?![a-z0-9])", name, re.IGNORECASE):
            raise ValueError("Astra models are disabled in Clu.")
        self._model = name

    def call(self, messages: list[dict], **kwargs) -> dict:
        on_tool_call = kwargs.pop("on_tool_call", None)
        on_status = kwargs.pop("on_status", None)
        on_step_intent = kwargs.pop("on_step_intent", None)
        cancel_event = kwargs.pop("cancel_event", None)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Model request interrupted by user")
        if self.reasoning_effort is not None and "reasoning" not in kwargs:
            kwargs["reasoning"] = {"effort": self.reasoning_effort}

        formatted = self._format_input(messages)
        try:
            if any(callback is not None for callback in (on_tool_call, on_status, on_step_intent, cancel_event)):
                # A stream can fail after the SDK has returned its iterator, where
                # the SDK's own request retries no longer apply. Retry transient
                # failures only while no callback output has escaped to the caller.
                emitted = False

                def track(callback):
                    if callback is None:
                        return None
                    def wrapped(value):
                        nonlocal emitted
                        emitted = True
                        callback(value)
                    return wrapped

                def pause_retry(delay):
                    if cancel_event is not None and cancel_event.wait(delay):
                        raise InterruptedError("Model retry interrupted")

                def once():
                    return self._create_streaming(
                        formatted,
                        track(on_tool_call),
                        track(on_status),
                        on_step_intent=track(on_step_intent),
                        cancel_event=cancel_event,
                        **kwargs,
                    )

                response = call_with_retries(
                    once,
                    max_attempts=self.max_retries,
                    base_delay_sec=self.retry_base_delay_sec,
                    max_delay_sec=self.retry_max_delay_sec,
                    is_retryable=lambda error: (not emitted) and is_transient_error(error),
                    on_retry=self._log_retry,
                    **({"sleep": pause_retry} if cancel_event is not None else {}),
                )
            else:
                # Non-streaming path (BaseAgent.query) needs the same transient retries;
                # otherwise a single APITimeoutError aborts the whole agent run.
                response = call_with_retries(
                    lambda: self.client.responses.create(
                        model=self.model,
                        input=formatted,
                        **kwargs,
                    ),
                    max_attempts=self.max_retries,
                    base_delay_sec=self.retry_base_delay_sec,
                    max_delay_sec=self.retry_max_delay_sec,
                    on_retry=self._log_retry,
                )
        except Exception as error:
            # SDK/API errors frequently include a request ID and response metadata;
            # preserve the original exception so callers can retry or diagnose it.
            if self.debug:
                print(f"OpenAI request failed: {type(error).__name__}: {error}", file=sys.stderr)
            raise
        return self._message_from_response(response)

    def _log_retry(self, error: BaseException, attempt: int, delay: float) -> None:
        if self.debug:
            print(
                f"Retrying transient OpenAI failure ({attempt}/{self.max_retries - 1}) "
                f"in {delay:.1f}s: {type(error).__name__}: {error}",
                file=sys.stderr,
            )

    def _message_from_response(self, response) -> dict:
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

    def _create_streaming(self, formatted, on_tool_call, on_status, *, on_step_intent=None, cancel_event=None, **kwargs):
        """Show each function call as the model emits it, before the response ends."""
        kwargs.pop("stream", None)
        def create_stream():
            return self.client.responses.create(
                model=self.model, input=formatted, stream=True, **kwargs,
            )

        stream = None if cancel_event is not None else create_stream()
        names: dict[int, tuple[str, str | None]] = {}
        response = None
        last_status = None
        public_text = None
        sent_intent = False
        events = _iter_stream(create_stream, cancel_event) if cancel_event is not None else stream
        for event in events:
            event_type = self._get(event, "type")
            if event_type == "response.output_item.added":
                item = self._get(event, "item")
                if self._get(item, "type") != "function_call":
                    continue
                if on_step_intent is not None and public_text and not sent_intent:
                    on_step_intent(public_text)
                    sent_intent = True
                index = self._get(event, "output_index")
                name = self._get(item, "name") or "tool"
                call_id = self._get(item, "call_id")
                names[index] = (name, call_id)
                if on_tool_call is not None:
                    on_tool_call(self._tool_call_from_item(item))
            elif event_type == "response.function_call_arguments.done" and on_tool_call is not None:
                index = self._get(event, "output_index")
                name, call_id = names.get(index, ("tool", None))
                on_tool_call(
                    {
                        "name": name,
                        "args": self._parse_args(self._get(event, "arguments", {})),
                        **({"call_id": call_id} if call_id else {}),
                    }
                )
            elif event_type == "response.output_text.done" and not names:
                public_text = self._get(event, "text")
            elif event_type == "response.reasoning_summary_text.done" and on_status is not None:
                last_status = _emit_status(on_status, self._get(event, "text"), last_status)
            elif event_type == "response.reasoning_summary_part.done" and on_status is not None:
                part = self._get(event, "part")
                text = self._get(part, "text") if part is not None else None
                last_status = _emit_status(on_status, text, last_status)
            elif event_type is _STREAM_FINAL and response is None:
                response = self._get(event, "stream").get_final_response()
            elif event_type in {"response.completed", "response.incomplete", "response.failed"}:
                response = self._get(event, "response")
        if response is None and hasattr(stream, "get_final_response"):
            response = stream.get_final_response()
        if response is None:
            raise RuntimeError("model stream ended without a response")
        return response

    def _tool_call_from_item(self, item) -> dict:
        tool_call = {
            "name": self._get(item, "name") or "tool",
            "args": self._parse_args(self._get(item, "arguments", {})),
        }
        call_id = self._get(item, "call_id")
        if call_id is not None:
            tool_call["call_id"] = call_id
        return tool_call

    def _parse_args(self, args) -> dict:
        if isinstance(args, str):
            try:
                args = json.loads(args) if args else {}
            except json.JSONDecodeError:
                return {}
        if isinstance(args, dict):
            return args
        return {}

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

        if role not in {"assistant", "system", "developer", "user"}:
            # Local transcripts record control messages such as role "exit".
            # The Responses API rejects any other role, which then gets saved
            # as another exit message and breaks every later resume.
            content = message.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, default=str)
            return {
                "role": "user",
                "content": (
                    f"Internal '{role}' transcript entry (not a new instruction):\n{content}"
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
