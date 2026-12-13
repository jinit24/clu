import unittest

from clu.agents.base_agent import BaseAgent
from clu.context.budget import estimate_tokens
from clu.context import InMemoryContext
from clu.context.compactor import ContextCompactor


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


class BaseAgentTest(unittest.TestCase):
    def test_run_initializes_context_with_task_content(self):
        model = FakeModel([{"role": "assistant", "content": "done"}])
        agent = BaseAgent(model=model, tools=[])
        agent.max_loop_count = 1

        result = agent.run("hello")

        self.assertEqual(agent.context.messages()[0]["role"], "system")
        self.assertEqual(agent.context.messages()[1], {"role": "user", "content": "hello"})
        self.assertEqual(result["role"], "assistant")

    def test_system_prompt_describes_json_bash_tool_calls(self):
        model = FakeModel([{"role": "assistant", "content": "done"}])
        agent = BaseAgent(model=model, tools=[])
        agent.max_loop_count = 1

        agent.run("hello")

        system_prompt = agent.context.messages()[0]["content"]
        self.assertIn('"tool_calls"', system_prompt)
        self.assertIn('"name": "bash"', system_prompt)
        self.assertIn("Do not explain what you would do", system_prompt)
        self.assertIn("Each tool describes its own limits", system_prompt)
        self.assertIn("full history is sent on every call", system_prompt)
        self.assertIn("remaining input", system_prompt)
        self.assertNotIn("Do not list or print a whole tree", system_prompt)
        self.assertIn('"evidence"', system_prompt)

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
        agent = BaseAgent(model=inner, tools=[], compactor=ContextCompactor(inner))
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
            ["system", "user", "assistant"],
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
        agent = BaseAgent(model=model, tools=[], context=context)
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


if __name__ == "__main__":
    unittest.main()
