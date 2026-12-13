import unittest

from clu.agents.base_agent import BaseAgent


class FakeModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.seen_messages = []

    def call(self, messages, **kwargs):
        self.seen_messages.append(list(messages))
        return self.responses.pop(0)


class ScriptedSteer:
    def __init__(self, waiting=()):
        self.ready = []
        self.waiting = list(waiting)

    def push(self, line):
        self.ready.append(line)

    def drain(self):
        lines = self.ready
        self.ready = []
        return lines

    def wait(self):
        if self.ready:
            return self.ready.pop(0)
        if not self.waiting:
            return None
        return self.waiting.pop(0)


class InteractiveAgentTest(unittest.TestCase):
    def test_continues_the_same_context_after_a_final_answer(self):
        from clu.agents.interactive import InteractiveAgent

        model = FakeModel(
            [
                {"role": "assistant", "content": "first"},
                {"role": "assistant", "content": "second"},
            ]
        )
        agent = InteractiveAgent(model=model, tools=[])
        agent.max_loop_count = 4

        result = agent.run("start", source=ScriptedSteer(["now do the next part", "/exit"]))

        self.assertEqual(result["content"], "second")
        self.assertNotEqual(result.get("content"), "MaxLoopCountExceeded")
        self.assertEqual(_user_text(model.seen_messages[0]), ["start"])
        self.assertEqual(_user_text(model.seen_messages[1]), ["start", "now do the next part"])
        self.assertEqual(len(model.seen_messages), 2)

    def test_steers_at_the_next_turn_boundary_after_a_tool_call(self):
        from clu.agents.interactive import InteractiveAgent

        source = ScriptedSteer()

        class Tool:
            name = "echo"

            def call(self, args):
                source.push("look at tests")
                return {"ok": True}

        model = FakeModel(
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"name": "echo", "args": {}}],
                },
                {"role": "assistant", "content": "done"},
            ]
        )
        agent = InteractiveAgent(model=model, tools=[Tool()])
        agent.max_loop_count = 4

        result = agent.run("start", source=source)

        self.assertEqual(result["content"], "done")
        self.assertEqual(_user_text(model.seen_messages[0]), ["start"])
        self.assertEqual(_user_text(model.seen_messages[1]), ["start", "look at tests"])
        self.assertEqual(model.seen_messages[1][-2]["role"], "tool")

    def test_keeps_running_past_the_loop_cap_until_exit(self):
        from clu.agents.interactive import InteractiveAgent

        model = FakeModel(
            [
                {"role": "assistant", "content": "one"},
                {"role": "assistant", "content": "two"},
                {"role": "assistant", "content": "three"},
            ]
        )
        agent = InteractiveAgent(model=model, tools=[])
        agent.max_loop_count = 1

        result = agent.run("start", source=ScriptedSteer(["next", "again", "/exit"]))

        self.assertEqual(result["content"], "three")
        self.assertEqual(len(model.seen_messages), 3)

    def test_cost_limit_after_answer_returns_cost_limit_status(self):
        from clu.agents.interactive import InteractiveAgent

        class CostedModel:
            def call(self, messages, **kwargs):
                return {
                    "role": "assistant",
                    "content": "answer",
                    "extra": {"cost_usd": 1.0053},
                }

        agent = InteractiveAgent(model=CostedModel(), tools=[], max_cost=1.0)
        shown = []
        result = agent.run("start", source=ScriptedSteer(["continue"]), on_result=shown.append)

        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]["content"], "answer")
        self.assertEqual(result["content"], "CostLimitExceeded")
        self.assertEqual(result["cost_usd"], 1.0053)
        self.assertEqual(agent.loop_count, 1)

    def test_base_agent_run_does_not_read_a_later_message(self):
        model = FakeModel(
            [
                {"role": "assistant", "content": "first"},
                {"role": "assistant", "content": "should not run"},
            ]
        )
        agent = BaseAgent(model=model, tools=[])
        agent.max_loop_count = 4

        result = agent.run("start")

        self.assertEqual(result["content"], "first")
        self.assertEqual(len(model.seen_messages), 1)


def _user_text(messages):
    return [message["content"] for message in messages if message.get("role") == "user"]


if __name__ == "__main__":
    unittest.main()
