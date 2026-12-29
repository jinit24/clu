import threading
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
    def test_interrupt_returns_to_steer_and_runs_follow_up(self):
        from clu.agents.interactive import InteractiveAgent

        source = ScriptedSteer(["continue", "/exit"])
        source.interrupt_event = threading.Event()
        started = threading.Event()

        class InterruptibleModel:
            def __init__(self):
                self.seen_messages = []
                self.calls = 0

            def call(self, messages, **kwargs):
                self.seen_messages.append(list(messages))
                self.calls += 1
                if self.calls == 1:
                    started.set()
                    cancel_event = kwargs["cancel_event"]
                    if not cancel_event.wait(timeout=1):
                        raise AssertionError("test did not deliver Escape")
                    raise InterruptedError("cancelled")
                return {"role": "assistant", "content": "continued"}

        model = InterruptibleModel()
        agent = InteractiveAgent(model=model, tools=[], max_keep_going_nudges=0)
        results = []
        result_holder = []

        worker = threading.Thread(
            target=lambda: result_holder.append(
                agent.run("start", source=source, on_result=results.append)
            )
        )
        worker.start()
        self.assertTrue(started.wait(timeout=1), "agent did not start its first model call")
        source.interrupt_event.set()
        worker.join(timeout=2)

        self.assertFalse(worker.is_alive(), "agent failed to resume after Escape")
        self.assertEqual(model.calls, 2)
        self.assertEqual(result_holder[0]["content"], "continued")
        self.assertIn("Interrupted by user.", [r.get("content") for r in results])
        self.assertEqual(_user_text(model.seen_messages[1]), ["start", "continue"])

    def test_continues_the_same_context_after_a_final_answer(self):
        from clu.agents.interactive import InteractiveAgent

        model = FakeModel(
            [
                {"role": "assistant", "content": "first"},
                {"role": "assistant", "content": "second"},
            ]
        )
        agent = InteractiveAgent(model=model, tools=[], max_keep_going_nudges=0)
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
        agent = InteractiveAgent(model=model, tools=[Tool()], max_keep_going_nudges=0)
        agent.max_loop_count = 4

        result = agent.run("start", source=source)

        self.assertEqual(result["content"], "done")
        self.assertEqual(_user_text(model.seen_messages[0]), ["start"])
        self.assertEqual(_user_text(model.seen_messages[1]), ["start", "look at tests"])
        self.assertEqual(model.seen_messages[1][-2]["role"], "tool")

    def test_input_arriving_during_model_call_is_added_to_the_next_call(self):
        from clu.agents.interactive import InteractiveAgent

        source = ScriptedSteer()

        class Model:
            def __init__(self):
                self.seen_messages = []

            def call(self, messages, **kwargs):
                self.seen_messages.append(list(messages))
                if len(self.seen_messages) == 1:
                    # Simulate a person typing while inference is in progress.
                    source.push("please also inspect the tests")
                return {"role": "assistant", "content": f"answer {len(self.seen_messages)}"}

        model = Model()
        agent = InteractiveAgent(model=model, tools=[], max_keep_going_nudges=0)
        result = agent.run("start", source=source)

        self.assertEqual(result["content"], "answer 2")
        self.assertEqual(_user_text(model.seen_messages[0]), ["start"])
        self.assertEqual(
            _user_text(model.seen_messages[1]),
            ["start", "please also inspect the tests"],
        )

    def test_keeps_running_past_the_loop_cap_until_exit(self):
        from clu.agents.interactive import InteractiveAgent

        model = FakeModel(
            [
                {"role": "assistant", "content": "one"},
                {"role": "assistant", "content": "two"},
                {"role": "assistant", "content": "three"},
            ]
        )
        agent = InteractiveAgent(model=model, tools=[], max_keep_going_nudges=0)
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

        agent = InteractiveAgent(model=CostedModel(), tools=[], max_cost=1.0, max_keep_going_nudges=0)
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
        agent = BaseAgent(model=model, tools=[], max_keep_going_nudges=0)
        agent.max_loop_count = 4

        result = agent.run("start")

        self.assertEqual(result["content"], "first")

    def test_factory_run_forwards_interactive_steer_arguments(self):
        from tempfile import TemporaryDirectory

        from clu.agents.interactive import InteractiveAgent
        from clu.run.factory import build_agent

        with TemporaryDirectory() as directory:
            agent = build_agent(
                "demo",
                "test",
                directory,
                1.0,
                2,
                schedule_root=None,
                agent_cls=InteractiveAgent,
                enable_subagents=False,
                enable_web=False,
            )
            agent.max_keep_going_nudges = 0
            result = agent.run("hi", source=ScriptedSteer([]), on_result=lambda _result: None)

        self.assertEqual(result["role"], "assistant")
        self.assertIn("Demo response", result["content"])

    def test_skips_empty_startup_checkpoint_and_shows_answer_first(self):
        from clu.agents.interactive import InteractiveAgent

        events = []

        class TrackingModel:
            def call(self, messages, **kwargs):
                events.append("model")
                return {"role": "assistant", "content": "done", "extra": {"cost_usd": 0}}

        class TrackingCheckpoint:
            def load(self):
                return None

            def update(self, model, messages, previous):
                events.append("checkpoint")
                return {}, 0

        agent = InteractiveAgent(model=TrackingModel(), tools=[], max_keep_going_nudges=0)
        agent.checkpoint_store = TrackingCheckpoint()
        shown = []

        def on_result(turn):
            events.append("shown")
            shown.append(turn)

        result = agent.run("start", source=ScriptedSteer(["/exit"]), on_result=on_result)

        self.assertEqual(shown[0]["content"], "done")
        self.assertEqual(result["content"], "done")
        # One model call for the turn, then show, then checkpoint — never a
        # checkpoint before the first answer.
        self.assertEqual(events, ["model", "shown", "checkpoint", "checkpoint"])

    def test_shows_busy_steer_prompt_before_model_work(self):
        import io

        from clu.agents.interactive import InteractiveAgent
        from clu.run.display import TerminalDisplay, attach_display

        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        seen = {"before_model": ""}

        class Model:
            def call(self, messages, **kwargs):
                seen["before_model"] = stream.getvalue()
                return {"role": "assistant", "content": "done", "extra": {"cost_usd": 0.01}}

        class Steer(ScriptedSteer):
            def __init__(self):
                super().__init__(["/exit"])
                self.states = []

            def set_waiting(self, waiting):
                self.states.append(waiting)

        agent = InteractiveAgent(model=Model(), tools=[], max_keep_going_nudges=0)
        attach_display(agent, display)
        source = Steer()
        result = agent.run("start", source=source, on_result=lambda _r: None)

        self.assertEqual(result["content"], "done")
        self.assertIn(False, source.states)
        self.assertIn("applies after this step", seen["before_model"])
        self.assertIn("steer ›", seen["before_model"])


def _user_text(messages):
    return [message["content"] for message in messages if message.get("role") == "user"]


if __name__ == "__main__":
    unittest.main()
