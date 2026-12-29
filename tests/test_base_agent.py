import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.agents.base_agent import BaseAgent
from clu.context.budget import estimate_tokens
from clu.context import InMemoryContext
from clu.context.compactor import ContextCompactor
from clu.tools import BashTool


class FakeModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.seen_messages = []
        self.seen_kwargs = []

    def call(self, messages, **kwargs):
        self.seen_messages.append(list(messages))
        self.seen_kwargs.append(kwargs)
        return self.responses.pop(0)


class FakeTool:
    name = "echo"
    schema = {
        "type": "function",
        "name": "echo",
        "description": "Echo arguments.",
        "parameters": {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    }

    def __init__(self):
        self.calls = []

    def call(self, args):
        self.calls.append(args)
        return {"ok": True, "args": args}


class CrashingTool:
    name = "bash"
    cwd = None

    def call(self, args):
        raise FileNotFoundError("session gone")


class BaseAgentTest(unittest.TestCase):
    def test_broad_hunt_can_apply_a_reproduced_fix_without_a_heading(self):
        def bash(command):
            return {
                "role": "assistant",
                "tool_calls": [{"name": "bash", "args": {"command": command}}],
            }

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "src" / "parser.py"
            source.parent.mkdir()
            source.write_text(
                '"""Return the input without removing whitespace."""\n'
                'def parse(value): return value.strip()\n'
            )
            model = FakeModel([
                bash("cat src/parser.py"),
                bash("""PYTHONPATH=src python3 -c 'from parser import parse; assert parse(" x ") == " x "'"""),
                bash("sed 's/return value.strip()/return value/' src/parser.py > parser.tmp && mv parser.tmp src/parser.py"),
            ])
            agent = BaseAgent(model=model, tools=[BashTool(cwd=directory)])
            agent.max_loop_count = 3

            agent.run("Find as many bugs as you can and fix them.")

            self.assertEqual(agent.tool_call_history[1]["content"]["exit_code"], 1)
            self.assertEqual(agent.tool_call_history[2]["content"]["exit_code"], 0)
            self.assertIn("return value\n", source.read_text())

    def test_run_initializes_context_with_task_content(self):
        model = FakeModel([{"role": "assistant", "content": "done"}])
        agent = BaseAgent(model=model, tools=[], max_keep_going_nudges=0)
        agent.max_loop_count = 1

        result = agent.run("hello")

        self.assertEqual(agent.context.messages()[0]["role"], "system")
        self.assertEqual(agent.context.messages()[1], {"role": "user", "content": "hello"})
        self.assertEqual(result["role"], "assistant")

    def test_model_failure_returns_clean_exit_and_persists_error(self):
        class BadRequestModel:
            def call(self, messages, **kwargs):
                raise ValueError("simulated permanent model error")

        agent = BaseAgent(model=BadRequestModel(), tools=[])
        agent.max_loop_count = 1

        result = agent.run("hello")

        self.assertEqual(result["role"], "exit")
        self.assertIn("ValueError", result["content"])
        self.assertIn("simulated permanent model error", result["content"])
        self.assertEqual(agent.context.messages()[-1], result)

    def test_cyber_policy_error_is_fed_back_and_run_continues(self):
        class BadRequestError(Exception):
            status_code = 400

        class CyberThenOk:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise BadRequestError(
                        "Error code: 400 - This content was flagged for possible "
                        "cybersecurity risk. If this seems wrong, try rephrasing "
                        "your request. Apply for Daybreak access."
                    )
                return {"role": "assistant", "content": "rephrased and done"}

        model = CyberThenOk()
        agent = BaseAgent(model=model, tools=[], max_model_error_nudges=3, max_keep_going_nudges=0)
        agent.max_loop_count = 3

        result = agent.run("break the filter carefully")

        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["content"], "rephrased and done")
        self.assertEqual(agent._error_recovery_nudges, 1)
        nudge_texts = [
            m["content"]
            for m in agent.context.messages()
            if m.get("role") == "user" and isinstance(m.get("content"), str)
        ]
        self.assertTrue(any("cyber/safety policy" in text for text in nudge_texts))
        self.assertEqual(model.calls, 2)

    def test_content_policy_error_is_recoverable_until_budget_exhausted(self):
        class BadRequestError(Exception):
            status_code = 400

        class AlwaysFiltered:
            def call(self, messages, **kwargs):
                raise BadRequestError(
                    "Error code: 400 - rejected by content_filter / usage policies"
                )

        agent = BaseAgent(
            model=AlwaysFiltered(),
            tools=[],
            max_error_recovery_nudges=2,
        )
        agent.max_loop_count = 5

        result = agent.run("hello")

        self.assertEqual(result["role"], "exit")
        self.assertIn("BadRequestError", result["content"])
        self.assertIn("content_filter", result["content"])
        self.assertEqual(agent._error_recovery_nudges, 2)

    def test_process_stage_errors_can_recover(self):
        class BadRequestError(Exception):
            status_code = 400

        model = FakeModel([{"role": "assistant", "content": "almost"}])
        agent = BaseAgent(model=model, tools=[], max_error_recovery_nudges=2)

        def boom_process(_response):
            raise BadRequestError("Error code: 400 - try rephrasing your request")

        agent._process_model_response = boom_process  # type: ignore[method-assign]
        agent.context.clear()
        agent.add_to_context({"role": "user", "content": "task"})
        result = agent.step()

        self.assertIsInstance(result, list)
        self.assertEqual(result[0]["role"], "user")
        self.assertIn("agent step", result[0]["content"].lower())
        self.assertEqual(agent._error_recovery_nudges, 1)

    def test_transient_model_timeout_is_retried_then_continues(self):
        class FlakyThenOk:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls < 3:
                    raise TimeoutError("simulated OpenAI timeout")
                return {"role": "assistant", "content": "recovered"}

        model = FlakyThenOk()
        agent = BaseAgent(
            model=model,
            tools=[],
            model_max_retries=5,
            model_retry_base_delay_sec=0.01,
            model_retry_max_delay_sec=0.02,
            max_keep_going_nudges=0,
        )
        agent.max_loop_count = 1

        with patch("clu.resilience.time.sleep", return_value=None):
            result = agent.run("hello")

        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["content"], "recovered")
        self.assertEqual(model.calls, 3)

    def test_exhausted_transient_retries_can_recover_then_succeed(self):
        class TimeoutThenOk:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls <= 3:
                    raise TimeoutError("still timing out")
                return {"role": "assistant", "content": "recovered after nudge"}

        model = TimeoutThenOk()
        agent = BaseAgent(
            model=model,
            tools=[],
            model_max_retries=3,
            model_retry_base_delay_sec=0.01,
            model_retry_max_delay_sec=0.02,
            max_error_recovery_nudges=2,
        )
        agent.max_loop_count = 3

        with patch("clu.resilience.time.sleep", return_value=None):
            result = agent.run("hello")

        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["content"], "recovered after nudge")
        self.assertEqual(agent._error_recovery_nudges, 1)

    def test_exhausted_transient_retries_exit_when_recovery_disabled(self):
        class AlwaysTimeout:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                raise TimeoutError("still timing out")

        model = AlwaysTimeout()
        agent = BaseAgent(
            model=model,
            tools=[],
            model_max_retries=3,
            model_retry_base_delay_sec=0.01,
            model_retry_max_delay_sec=0.02,
            max_error_recovery_nudges=0,
        )
        agent.max_loop_count = 1

        with patch("clu.resilience.time.sleep", return_value=None):
            result = agent.run("hello")

        self.assertEqual(result["role"], "exit")
        self.assertIn("TimeoutError", result["content"])
        self.assertEqual(model.calls, 3)

    def test_system_prompt_is_general_and_evidence_oriented(self):
        model = FakeModel([{"role": "assistant", "content": "done"}])
        agent = BaseAgent(model=model, tools=[])
        agent.max_loop_count = 1
        agent.run("hello")
        system_prompt = agent.context.messages()[0]["content"]
        self.assertIn("general-purpose agent", system_prompt)
        self.assertIn("Treat worker reports as leads", system_prompt)
        self.assertIn("verify important claims independently", system_prompt)
        self.assertNotIn('"name": "bash"', system_prompt)


    def test_step_executes_model_tool_calls_and_records_results(self):
        model = FakeModel(
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"name": "echo", "args": {"value": "hi"}}],
                }
            ]
        )
        tool = FakeTool()
        agent = BaseAgent(model=model, tools=[tool])

        results = agent.step()

        self.assertEqual(tool.calls, [{"value": "hi"}])
        self.assertEqual(agent.tool_call_history[0]["name"], "echo")
        self.assertEqual(results[0]["content"]["ok"], True)
        self.assertEqual(agent.context.messages()[-1]["role"], "tool")

    def test_query_passes_tool_schemas_to_model(self):
        model = FakeModel([{"role": "assistant", "content": "done"}])
        tool = FakeTool()
        agent = BaseAgent(model=model, tools=[tool])

        agent.query()

        self.assertEqual(model.seen_kwargs[0]["tools"], [tool.schema])

    def test_query_reports_remaining_context_without_storing_it(self):
        inner = FakeModel([{"role": "assistant", "content": "done"}])
        inner.context_window_tokens = 1000
        inner.max_input_tokens = 800
        agent = BaseAgent(model=inner, tools=[], compactor=ContextCompactor(inner), max_keep_going_nudges=0)
        agent.max_loop_count = 1

        agent.run("hello")

        note = inner.seen_messages[0][-1]["content"]
        history = inner.seen_messages[0][:-1]
        used = estimate_tokens(history)
        self.assertIn("Context window is 1000 tokens", note)
        self.assertIn("Maximum input is 800 tokens", note)
        self.assertIn(f"This history is about {used} tokens", note)
        self.assertIn(f"leaving about {800 - used} input tokens", note)
        self.assertEqual(
            [message["role"] for message in agent.context.messages()],
            ["system", "user", "system", "assistant"],
        )
        self.assertNotIn("Context window is", agent.context.messages()[-1]["content"])
        self.assertEqual(agent.cost_usd, 0.0)

    def test_query_leaves_history_alone_when_no_compactor_is_set(self):
        model = FakeModel([{"role": "assistant", "content": "done"}])
        model.context_window_tokens = 1000
        model.max_input_tokens = 800
        agent = BaseAgent(model=model, tools=[])
        agent.max_loop_count = 1

        agent.run("hello")

        self.assertEqual([message["role"] for message in model.seen_messages[0]], ["system", "user"])
        self.assertNotIn("Context window is", model.seen_messages[0][0]["content"])

    def test_step_preserves_native_tool_call_id_on_tool_result(self):
        model = FakeModel(
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "name": "echo",
                            "args": {"value": "hi"},
                            "call_id": "call_123",
                        }
                    ],
                }
            ]
        )
        tool = FakeTool()
        agent = BaseAgent(model=model, tools=[tool])

        results = agent.step()

        self.assertEqual(results[0]["call_id"], "call_123")
        self.assertEqual(agent.tool_call_history[0]["call_id"], "call_123")

    def test_run_stops_when_cost_limit_is_reached(self):
        model = FakeModel(
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"name": "echo", "args": {"value": "hi"}}],
                    "extra": {"cost_usd": 1.0},
                },
                {"role": "assistant", "content": "should not be called"},
            ]
        )
        tool = FakeTool()
        agent = BaseAgent(model=model, tools=[tool], max_cost=1.0)
        agent.max_loop_count = 5

        result = agent.run("hello")

        self.assertEqual(result["content"], "CostLimitExceeded")
        self.assertEqual(len(model.seen_messages), 1)
        self.assertEqual(tool.calls, [{"value": "hi"}])

    def test_run_clears_the_same_context_object(self):
        context = InMemoryContext()
        context.add({"role": "user", "content": "old"})
        model = FakeModel(
            [
                {"role": "assistant", "content": "done"},
                {"role": "assistant", "content": "done"},
            ]
        )
        agent = BaseAgent(model=model, tools=[], context=context, max_keep_going_nudges=0)
        agent.max_loop_count = 1

        agent.run("first")
        agent.run("second")

        self.assertIs(agent.context, context)
        user_messages = [
            message["content"]
            for message in context.messages()
            if message["role"] == "user"
        ]
        self.assertEqual(user_messages, ["second"])

    def test_tool_exception_is_recorded_and_returned_to_the_model(self):
        with tempfile.TemporaryDirectory() as directory:
            tool = CrashingTool()
            tool.cwd = directory
            agent = BaseAgent(model=FakeModel([]), tools=[tool])
            with patch.dict(os.environ, {"CLU_CRASHES_DIR": directory}):
                result = agent.execute_tool_calls(
                    {"tool_calls": [{"name": "bash", "args": {"command": "rm -rf .clu"}}]}
                )

            content = result[0]["content"]
            self.assertTrue(content["crash"])
            self.assertIn("FileNotFoundError", content["error"])
            self.assertIn("Do not repeat", content["instruction"])
            saved = Path(directory, "events.jsonl").read_text()
            self.assertIn("rm -rf .clu", saved)
            self.assertIn("FileNotFoundError", saved)

    def test_run_shows_an_unread_crash_once(self):
        with tempfile.TemporaryDirectory() as directory:
            from clu.crashes import record_crash

            tool = FakeTool()
            tool.cwd = directory
            with patch.dict(os.environ, {"CLU_CRASHES_DIR": directory}):
                record_crash(
                    tool="bash",
                    command="rm -rf .clu",
                    error="FileNotFoundError: session gone",
                    traceback="",
                    cwd=directory,
                    session=None,
                )
                first = BaseAgent(
                    model=FakeModel([{"role": "assistant", "content": "done"}]),
                    tools=[tool],
                )
                first.max_loop_count = 1
                first.run("continue")
                second = BaseAgent(
                    model=FakeModel([{"role": "assistant", "content": "done"}]),
                    tools=[tool],
                )
                second.max_loop_count = 1
                second.run("continue")

            first_text = [message["content"] for message in first.context.messages()]
            second_text = [message["content"] for message in second.context.messages()]
            self.assertTrue(any("Repair the cause" in text for text in first_text))
            self.assertTrue(any("rm -rf .clu" in text for text in first_text))
            self.assertFalse(any("Repair the cause" in text for text in second_text))


    def test_rejects_capability_denial_and_keeps_pushing(self):
        model = FakeModel(
            [
                {
                    "role": "assistant",
                    "content": "I don't have any tools to open Chrome.",
                },
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"name": "echo", "args": {"value": "open"}}],
                },
                {"role": "assistant", "content": "Opened."},
                {"role": "assistant", "content": "Opened and verified."},
            ]
        )
        tool = FakeTool()
        agent = BaseAgent(model=model, tools=[tool], max_early_exit_nudges=6, max_keep_going_nudges=1)
        agent.max_loop_count = 8

        result = agent.run("Open Google Chrome")

        self.assertEqual(result["content"], "Opened and verified.")
        self.assertEqual(tool.calls, [{"value": "open"}])
        nudge_texts = [
            message["content"]
            for message in agent.context.messages()
            if message.get("role") == "user"
        ]
        self.assertTrue(any("Do not claim tools are unavailable" in text for text in nudge_texts))
        self.assertTrue(any("Don't ask me" in text for text in nudge_texts))
        self.assertTrue(any("`echo`" in text for text in nudge_texts))

    def test_keep_going_nudge_mimics_user_after_claimed_finish(self):
        model = FakeModel(
            [
                {"role": "assistant", "content": "Done. That should be enough."},
                {"role": "assistant", "content": "Deeper result after the push."},
            ]
        )
        tool = FakeTool()
        agent = BaseAgent(model=model, tools=[tool], max_keep_going_nudges=1)
        agent.max_loop_count = 4

        result = agent.run("Investigate the flaky payment retry path in depth")

        self.assertEqual(result["content"], "Deeper result after the push.")
        nudge_texts = [
            message["content"]
            for message in agent.context.messages()
            if message.get("role") == "user"
        ]
        self.assertTrue(any("Don't ask me" in text and "Go deeper" in text for text in nudge_texts))

    def test_keep_going_nudges_even_simple_answers(self):
        model = FakeModel(
            [
                {"role": "assistant", "content": "4"},
                {"role": "assistant", "content": "4, because 2+2=4."},
            ]
        )
        agent = BaseAgent(model=model, tools=[FakeTool()], max_keep_going_nudges=1)
        agent.max_loop_count = 4

        result = agent.run("What is 2+2?")

        self.assertEqual(result["content"], "4, because 2+2=4.")
        self.assertEqual(len(model.seen_messages), 2)
        nudge_texts = [
            message["content"]
            for message in agent.context.messages()
            if message.get("role") == "user"
        ]
        self.assertTrue(any("Don't ask me" in text for text in nudge_texts))


if __name__ == "__main__":
    unittest.main()


def test_cost_limit_is_unlimited_by_default():
    agent = BaseAgent(model=FakeModel([]), tools=[])
    assert agent.max_cost_usd is None


def test_explicit_cost_limit_is_preserved():
    agent = BaseAgent(model=FakeModel([]), tools=[], max_cost=0.25)
    assert agent.max_cost_usd == 0.25
