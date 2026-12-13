import unittest

from clu.agents.interactive import InteractiveAgent
from clu.context.jsonl import JsonlContext
from tempfile import TemporaryDirectory


class FakeModel:
    def __init__(self):
        self.seen = []

    def call(self, messages, **kwargs):
        self.seen.append(messages)
        return {"role": "assistant", "content": "continued"}


class EndImmediately:
    def __init__(self):
        self.turn = 0

    def drain(self):
        self.turn += 1
        return [] if self.turn == 1 else ["/exit"]

    def wait(self):
        return "/exit"


class SessionRecoveryTest(unittest.TestCase):
    def test_interactive_run_preserves_resumed_history_and_appends_new_task(self):
        with TemporaryDirectory() as directory:
            context = JsonlContext(f"{directory}/session.jsonl")
            self._exercise_resume(context)

    def _exercise_resume(self, context):
        context.add(
            {"role": "system", "content": "earlier system"},
            {"role": "user", "content": "earlier task"},
            {"role": "assistant", "content": "earlier answer"},
        )
        model = FakeModel()
        agent = InteractiveAgent(model=model, tools=[], context=context)
        result = agent.run("follow-up", source=EndImmediately())
        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["content"], "continued")
        history = context.messages()
        self.assertEqual(history[0]["content"], "earlier system")
        self.assertEqual(history[1]["content"], "earlier task")
        self.assertEqual(history[3]["content"], "follow-up")
        self.assertEqual(model.seen[0][2]["content"], "earlier answer")
