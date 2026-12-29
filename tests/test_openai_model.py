import json
import os
import threading
import unittest
from unittest.mock import patch

from clu.models.openai import OpenAIModel


class FakeResponses:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeClient:
    def __init__(self, response):
        self.responses = FakeResponses(response)


class OpenAIModelTest(unittest.TestCase):
    def test_astra_is_rejected_before_creating_a_client(self):
        def unexpected_client(**kwargs):
            self.fail("A blocked model must not create an API client")

        for name in ("gpt-6.3-astra", "GPT-6-ASTRA-preview", "ft:gpt-6-astra:org:custom"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "Astra.*disabled"):
                    OpenAIModel(model=name, api_key="test", openai_client_factory=unexpected_client)

    def test_switching_models_cannot_select_astra(self):
        client = FakeClient({"output_text": "ok"})
        model = OpenAIModel(model="gpt-6.2-sol", client=client)

        with self.assertRaisesRegex(ValueError, "Astra.*disabled"):
            model.model = "gpt-6.3-astra"
        model.call([{"role": "user", "content": "hi"}])

        self.assertEqual([call["model"] for call in client.responses.calls], ["gpt-6.2-sol"])

    def test_cancel_event_closes_a_blocked_response_stream(self):
        class BlockingStream:
            def __init__(self):
                self.closed = threading.Event()
                self.reading = threading.Event()

            def __iter__(self):
                return self

            def __next__(self):
                self.reading.set()
                if not self.closed.wait(timeout=2):
                    raise AssertionError("stream was not closed after cancellation")
                raise RuntimeError("stream closed")

            def close(self):
                self.closed.set()

        stream = BlockingStream()
        client = FakeClient(stream)
        model = OpenAIModel(model="test-model", client=client)
        cancel_event = threading.Event()
        errors = []

        def call_model():
            try:
                model.call([{"role": "user", "content": "hi"}], cancel_event=cancel_event)
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=call_model)
        worker.start()
        self.assertTrue(stream.reading.wait(timeout=1), "stream never started reading")
        cancel_event.set()
        worker.join(timeout=1)

        self.assertFalse(worker.is_alive(), "cancellation did not unblock the stream")
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], InterruptedError)
        self.assertTrue(stream.closed.is_set())

    def test_gpt_6_luna_exposes_its_context_window(self):
        model = OpenAIModel(model="gpt-6-luna", client=FakeClient({}))

        self.assertEqual(model.context_window_tokens, 1_050_000)
        self.assertEqual(model.max_input_tokens, 922_000)

    def test_unknown_model_has_no_assumed_context_window(self):
        model = OpenAIModel(model="test-model", client=FakeClient({}))

        self.assertIsNone(model.context_window_tokens)
        self.assertIsNone(model.max_input_tokens)

    def test_call_uses_python_sdk_responses_create(self):
        client = FakeClient(
            {
                "output_text": "hello",
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }
        )
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(
            client.responses.calls,
            [
                {
                    "model": "test-model",
                    "input": [{"role": "user", "content": "hi"}],
                    "reasoning": {"effort": "high"},
                }
            ],
        )
        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["content"], "hello")
        self.assertIn("cost_usd", result["extra"])
        self.assertNotIn("cost", result["extra"])

    def test_call_requests_high_reasoning_effort_by_default(self):
        client = FakeClient({"output_text": "hello"})
        model = OpenAIModel(model="test-model", client=client)

        model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(client.responses.calls[0]["reasoning"], {"effort": "high"})

    def test_call_preserves_explicit_reasoning_argument(self):
        client = FakeClient({"output_text": "hello"})
        model = OpenAIModel(model="test-model", client=client)

        model.call(
            [{"role": "user", "content": "hi"}],
            reasoning={"effort": "low"},
        )

        self.assertEqual(client.responses.calls[0]["reasoning"], {"effort": "low"})

    def test_call_passes_native_tool_schemas_to_responses_api(self):
        client = FakeClient({"output_text": "hello"})
        model = OpenAIModel(model="test-model", client=client)
        tools = [
            {
                "type": "function",
                "name": "bash",
                "description": "Run a shell command.",
                "parameters": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                    "additionalProperties": False,
                },
            }
        ]

        model.call([{"role": "user", "content": "hi"}], tools=tools)

        self.assertEqual(client.responses.calls[0]["tools"], tools)

    def test_call_parses_native_function_call_output(self):
        client = FakeClient(
            {
                "output": [
                    {
                        "type": "function_call",
                        "name": "bash",
                        "arguments": json.dumps({"command": "pwd"}),
                        "call_id": "call_123",
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }
        )
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(
            result["tool_calls"],
            [{"name": "bash", "args": {"command": "pwd"}, "call_id": "call_123"}],
        )

    def test_call_formats_native_function_call_outputs_for_api_input(self):
        client = FakeClient({"output_text": "done"})
        model = OpenAIModel(model="test-model", client=client)

        model.call(
            [
                {"role": "user", "content": "task"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "name": "bash",
                            "args": {"command": "pwd"},
                            "call_id": "call_123",
                        }
                    ],
                },
                {
                    "role": "tool",
                    "name": "bash",
                    "call_id": "call_123",
                    "content": {"stdout": "/tmp\n", "exit_code": 0},
                },
            ]
        )

        api_input = client.responses.calls[0]["input"]
        self.assertEqual(
            api_input[1],
            {
                "type": "function_call",
                "name": "bash",
                "arguments": json.dumps({"command": "pwd"}),
                "call_id": "call_123",
            },
        )
        self.assertEqual(api_input[2]["type"], "function_call_output")
        self.assertEqual(api_input[2]["call_id"], "call_123")
        self.assertIn('"stdout"', api_input[2]["output"])

    def test_call_formats_timed_out_tool_output_when_stdout_is_bytes(self):
        client = FakeClient({"output_text": "done"})
        model = OpenAIModel(model="test-model", client=client)

        model.call(
            [
                {
                    "role": "tool",
                    "name": "bash",
                    "call_id": "call_timeout",
                    "content": {
                        "command": "sleep 30",
                        "exit_code": None,
                        "stdout": b"hello\n",
                        "stderr": None,
                        "timed_out": True,
                    },
                }
            ]
        )

        output = json.loads(client.responses.calls[0]["input"][0]["output"])
        self.assertEqual(output["stdout"], "hello\n")
        self.assertEqual(output["stderr"], "")
        self.assertIs(output["timed_out"], True)

    def test_call_serializes_internal_tool_messages_for_api_input(self):
        client = FakeClient({"output_text": "done"})
        model = OpenAIModel(model="test-model", client=client)

        model.call(
            [
                {"role": "user", "content": "task"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"name": "bash", "args": {"command": "pwd"}}
                    ],
                },
                {
                    "role": "tool",
                    "name": "bash",
                    "content": {"stdout": "/tmp\n", "exit_code": 0},
                },
            ]
        )

        api_input = client.responses.calls[0]["input"]
        self.assertEqual(api_input[0], {"role": "user", "content": "task"})
        self.assertEqual(api_input[1]["role"], "assistant")
        self.assertIn('"tool_calls"', api_input[1]["content"])
        self.assertEqual(api_input[2]["role"], "user")
        self.assertIn("Tool result from bash", api_input[2]["content"])

    def test_call_rewrites_internal_exit_messages_before_the_api(self):
        client = FakeClient({"output_text": "done"})
        model = OpenAIModel(model="test-model", client=client)

        model.call(
            [
                {"role": "user", "content": "task"},
                {"role": "exit", "content": "Model call failed (APIError): spend limit"},
            ]
        )

        api_input = client.responses.calls[0]["input"]
        self.assertEqual([item["role"] for item in api_input], ["user", "user"])
        self.assertIn("Internal 'exit' transcript entry", api_input[1]["content"])
        self.assertIn("spend limit", api_input[1]["content"])
        self.assertNotIn("exit", [item["role"] for item in api_input])

    def test_call_parses_json_tool_call_output(self):
        client = FakeClient(
            {
                "output_text": json.dumps(
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"name": "bash", "args": {"command": "pwd"}}
                        ],
                    }
                )
            }
        )
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(result["tool_calls"][0]["name"], "bash")

    def test_call_parses_leading_json_tool_call_with_trailing_transcript(self):
        client = FakeClient(
            {
                "output_text": (
                    json.dumps(
                        {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {"name": "bash", "args": {"command": "pwd"}}
                            ],
                        }
                    )
                    + json.dumps({"role": "assistant", "content": "extra"})
                )
            }
        )
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(result["tool_calls"][0]["name"], "bash")
        self.assertEqual(result["tool_calls"][0]["args"]["command"], "pwd")

    def test_call_unwraps_tool_call_json_nested_in_content(self):
        client = FakeClient(
            {
                "output_text": json.dumps(
                    {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "role": "assistant",
                                "content": "",
                                "evidence": "Need to inspect the checkout root.",
                                "tool_calls": [
                                    {"name": "bash", "args": {"command": "pwd"}}
                                ],
                            }
                        ),
                    }
                )
            }
        )
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(result["tool_calls"][0]["name"], "bash")
        self.assertEqual(result["evidence"], "Need to inspect the checkout root.")

    def test_call_finds_tool_call_json_later_in_nested_transcript(self):
        client = FakeClient(
            {
                "output_text": json.dumps(
                    {
                        "role": "assistant",
                        "content": (
                            json.dumps(
                                {
                                    "role": "assistant",
                                    "content": "checking context",
                                    "evidence": "Need a plan before acting.",
                                }
                            )
                            + json.dumps(
                                {
                                    "role": "assistant",
                                    "content": "",
                                    "evidence": "Need to inspect files.",
                                    "tool_calls": [
                                        {"name": "bash", "args": {"command": "ls"}}
                                    ],
                                }
                            )
                        ),
                    }
                )
            }
        )
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(result["tool_calls"][0]["args"]["command"], "ls")
        self.assertEqual(result["evidence"], "Need to inspect files.")

    def test_call_accepts_sdk_response_objects(self):
        class Usage:
            input_tokens = 10
            output_tokens = 5

        class Response:
            output_text = "hello"
            usage = Usage()

        model = OpenAIModel(model="test-model", client=FakeClient(Response()))

        result = model.call([{"role": "user", "content": "hi"}])

        self.assertEqual(result["content"], "hello")
        self.assertEqual(result["extra"]["usage"]["input_tokens"], 10)

    def test_missing_sdk_has_clear_error(self):
        with self.assertRaisesRegex(RuntimeError, "pip install openai"):
            OpenAIModel(
                model="test-model",
                api_key="test-key",
                client=None,
                openai_client_factory=lambda **kwargs: (_ for _ in ()).throw(
                    ImportError("missing")
                ),
            )

    def test_reads_api_key_from_named_environment_variable(self):
        captured = {}

        def fake_factory(**kwargs):
            captured.update(kwargs)
            return FakeClient({"output_text": "hello"})

        with patch.dict(os.environ, {"CLU_OPENAI_API_KEY": "env-key"}, clear=True):
            OpenAIModel(
                model="test-model",
                env_var="CLU_OPENAI_API_KEY",
                openai_client_factory=fake_factory,
            )

        self.assertEqual(captured["api_key"], "env-key")

    def test_streaming_reports_a_tool_call_before_the_response_finishes(self):
        progress = []

        class StreamingResponses:
            def __init__(self):
                self.calls = []

            def create(self, **kwargs):
                self.calls.append(kwargs)

                def events():
                    yield {
                        "type": "response.output_item.added",
                        "output_index": 0,
                        "item": {
                            "type": "function_call",
                            "name": "bash",
                            "call_id": "call_1",
                            "arguments": "",
                        },
                    }
                    progress.append("after-name")
                    yield {
                        "type": "response.function_call_arguments.done",
                        "output_index": 0,
                        "arguments": json.dumps({"command": "ls"}),
                    }
                    progress.append("after-args")
                    yield {
                        "type": "response.reasoning_summary_text.done",
                        "text": "Looking through the repo",
                    }
                    yield {
                        "type": "response.reasoning_summary_part.done",
                        "part": {"text": "Looking through the repo", "type": "summary_text"},
                    }
                    yield {
                        "type": "response.completed",
                        "response": {
                            "output": [
                                {
                                    "type": "function_call",
                                    "name": "bash",
                                    "arguments": json.dumps({"command": "ls"}),
                                    "call_id": "call_1",
                                }
                            ],
                            "usage": {"input_tokens": 3, "output_tokens": 2},
                        },
                    }

                return events()

        responses = StreamingResponses()

        class StreamingClient:
            pass

        client = StreamingClient()
        client.responses = responses
        model = OpenAIModel(model="test-model", client=client)
        seen = []
        statuses = []

        result = model.call(
            [{"role": "user", "content": "hi"}],
            on_tool_call=lambda call: seen.append((dict(call), progress.copy())),
            on_status=statuses.append,
        )

        self.assertTrue(responses.calls[0]["stream"])
        self.assertEqual(seen[0][0]["name"], "bash")
        self.assertEqual(seen[0][0]["call_id"], "call_1")
        self.assertEqual(seen[0][1], [])
        self.assertEqual(seen[1][0]["args"], {"command": "ls"})
        self.assertEqual(seen[1][1], ["after-name"])
        self.assertEqual(statuses, ["Looking through the repo"])
        self.assertEqual(result["tool_calls"][0]["args"]["command"], "ls")
        self.assertEqual(result["tool_calls"][0]["call_id"], "call_1")

    def test_streaming_connection_reset_retries_before_callbacks_escape(self):
        class StreamingResponses:
            def __init__(self):
                self.calls = 0

            def create(self, **kwargs):
                self.calls += 1
                attempt = self.calls

                def events():
                    if attempt == 1:
                        class APIConnectionError(Exception):
                            pass
                        raise APIConnectionError("connection reset")
                    yield {"type": "response.completed", "response": {"output_text": "ok"}}

                return events()

        client = type("Client", (), {})()
        client.responses = StreamingResponses()
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}], on_status=lambda _: None)

        self.assertEqual(result["content"], "ok")
        self.assertEqual(client.responses.calls, 2)

    def test_streaming_server_error_without_status_retries(self):
        class StreamingResponses:
            def __init__(self):
                self.calls = 0

            def create(self, **kwargs):
                self.calls += 1
                attempt = self.calls

                def events():
                    if attempt == 1:
                        class APIError(Exception):
                            pass
                        raise APIError(
                            "An error occurred while processing your request. "
                            "You can retry your request."
                        )
                    yield {"type": "response.completed", "response": {"output_text": "ok"}}

                return events()

        client = type("Client", (), {})()
        client.responses = StreamingResponses()
        model = OpenAIModel(model="test-model", client=client)

        result = model.call([{"role": "user", "content": "hi"}], on_status=lambda _: None)

        self.assertEqual(result["content"], "ok")
        self.assertEqual(client.responses.calls, 2)

    def test_streaming_client_error_is_not_retried(self):
        class StreamingResponses:
            def __init__(self):
                self.calls = 0

            def create(self, **kwargs):
                self.calls += 1

                def events():
                    class APIError(Exception):
                        status_code = 400
                    raise APIError("invalid request")

                return events()

        client = type("Client", (), {})()
        client.responses = StreamingResponses()
        model = OpenAIModel(model="test-model", client=client)

        with self.assertRaises(Exception) as raised:
            model.call([{"role": "user", "content": "hi"}], on_status=lambda _: None)

        self.assertEqual(type(raised.exception).__name__, "APIError")
        self.assertEqual(client.responses.calls, 1)

    def test_missing_api_key_names_expected_environment_variable(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "CLU_OPENAI_API_KEY"):
                OpenAIModel(model="test-model", env_var="CLU_OPENAI_API_KEY")


if __name__ == "__main__":
    unittest.main()
