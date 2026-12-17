import unittest

from clu.agents.interactive import InteractiveAgent
from clu.context.jsonl import JsonlContext
from tempfile import TemporaryDirectory


class FakeModel:
    def __init__(self, checkpoint_responses=()):
        self.seen = []
        self.checkpoint_responses = list(checkpoint_responses)

    def call(self, messages, **kwargs):
        self.seen.append(messages)
        if messages and messages[0].get("role") == "system" and "continuation checkpoint" in messages[0].get("content", ""):
            if self.checkpoint_responses:
                content = self.checkpoint_responses.pop(0)
                return {"role": "assistant", "content": content, "extra": {"cost_usd": 0.01}}
            return {"role": "assistant", "content": '{"goal":"Investigate session restore","progress":[],"verified_findings":[],"open_questions":[],"next_steps":[]}'}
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

    def test_checkpoint_is_saved_and_restored_as_untrusted_handoff(self):
        import json
        from clu.context.checkpoints import CheckpointStore
        from pathlib import Path

        with TemporaryDirectory() as directory:
            session = Path(directory) / "session.jsonl"
            context = JsonlContext(session)
            checkpoint_json = json.dumps({
                "goal": "Investigate session restore",
                "progress": ["Found the resume entry point"],
                "verified_findings": [{"claim": "JSONL transcript persists", "evidence": ["message_index:2"]}],
                "open_questions": ["Test interruption"],
                "next_steps": ["Add crash recovery test"],
            })
            model = FakeModel([checkpoint_json])
            agent = InteractiveAgent(model=model, tools=[], context=context)
            agent.checkpoint_store = CheckpointStore(session)
            agent.run("research", source=EndImmediately())

            checkpoint = agent.checkpoint_store.load()
            self.assertEqual(checkpoint["goal"], "Investigate session restore")
            self.assertIn("updated_at", checkpoint)

            resumed_context = JsonlContext(session, resume=True)
            resumed_model = FakeModel([checkpoint_json])
            resumed = InteractiveAgent(model=resumed_model, tools=[], context=resumed_context)
            resumed.checkpoint_store = CheckpointStore(session)
            resumed.run("continue", source=EndImmediately())
            first_call = resumed_model.seen[0]
            self.assertTrue(any(
                message.get("role") == "system" and "model-generated handoff" in message.get("content", "")
                for message in first_call
            ))

    def test_invalid_checkpoint_output_does_not_replace_last_good_checkpoint(self):
        from clu.context.checkpoints import CheckpointStore

        with TemporaryDirectory() as directory:
            store = CheckpointStore(f"{directory}/session.jsonl")
            previous = {"goal": "known", "progress": [], "verified_findings": [], "open_questions": [], "next_steps": []}
            store.save(previous)
            with self.assertRaises(ValueError):
                store.update(FakeModel(["not json"]), [{"role": "user", "content": "task"}], previous)
            self.assertEqual(store.load(), previous)
            unsupported = '{"goal":"x","progress":[],"verified_findings":[{"claim":"not evidenced","evidence":[]}],"open_questions":[],"next_steps":[]}'
            with self.assertRaises(ValueError):
                store.update(FakeModel([unsupported]), [{"role": "user", "content": "task"}], previous)
            self.assertEqual(store.load(), previous)

    def _exercise_resume(self, context):
        context.add(
            {"role": "system", "content": "earlier system"},
            {"role": "user", "content": "earlier task"},
            {"role": "assistant", "content": "earlier answer"},
        )
        model = FakeModel()
        agent = InteractiveAgent(model=model, tools=[], context=context, max_keep_going_nudges=0)
        result = agent.run("follow-up", source=EndImmediately())
        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["content"], "continued")
        history = context.messages()
        self.assertEqual(history[0]["content"], "earlier system")
        self.assertEqual(history[1]["content"], "earlier task")
        self.assertEqual(history[3]["content"], "follow-up")
        self.assertEqual(model.seen[0][2]["content"], "earlier answer")
        self.assertEqual(len(model.seen), 1)
