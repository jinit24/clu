import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / "src"))
from clu.agents.interactive import InteractiveAgent
from clu.context.sessions import SessionStore


class FakeModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def complete(self, messages):
        self.requests.append([dict(message) for message in messages])
        return self.responses.pop(0)


class ResumeProtocolTests(unittest.TestCase):
    def _tool_round(self):
        return [
            {"role": "user", "content": "look up values"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call-a", "name": "lookup", "arguments": {"key": "a"}},
                {"id": "call-b", "name": "lookup", "arguments": {"key": "b"}},
            ]},
            {"role": "tool", "tool_call_id": "call-a", "content": "value-a"},
            {"role": "tool", "tool_call_id": "call-b", "content": "value-b"},
            {"role": "assistant", "content": "both values found"},
        ]

    def _write(self, path, messages):
        path.write_text("".join(json.dumps(message) + "\n" for message in messages), encoding="utf-8")

    def test_multiple_tool_results_are_preserved_by_call_id_and_order_on_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            context, _ = store.create("multi")
            self._write(context.path, self._tool_round())
            context, resumed = store.resume("multi")
            model = FakeModel([{"role": "assistant", "content": "continued"}])
            called = []
            result = InteractiveAgent(model, {"lookup": lambda **kw: called.append(kw)}, context).run("next", resumed=resumed)
            request = model.requests[0]
            calls = request[1]["tool_calls"]
            results = [m for m in request if m.get("role") == "tool"]
            self.assertEqual([m["tool_call_id"] for m in results], [c["id"] for c in calls])
            self.assertEqual([m["content"] for m in results], ["value-a", "value-b"])
            self.assertEqual(called, [])
            self.assertEqual(result["content"], "continued")

    def test_incomplete_tool_round_is_recoverable_without_replaying_call(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            context, _ = store.create("incomplete")
            messages = self._tool_round()[:2] + [self._tool_round()[2]]
            self._write(context.path, messages)
            context, resumed = store.resume("incomplete")
            called = []
            agent = InteractiveAgent(FakeModel([]), {"lookup": lambda **kw: called.append(kw)}, context)
            before = context.messages()
            try:
                agent.run("next", resumed=resumed)
            except Exception as error:
                self.assertRegex(str(error), "incomplete|missing|tool")
                self.assertIn(type(error).__name__, ("ValueError", "RuntimeError", "IncompleteToolCallError"))
            else:
                self.fail("resuming an incomplete tool round should raise a recoverable error")
            self.assertEqual(called, [])
            self.assertEqual(context.messages(), before)

    def test_truncated_final_record_keeps_valid_prefix_and_continues(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            context, _ = store.create("tail")
            context.add({"role": "user", "content": "old"})
            with context.path.open("a", encoding="utf-8") as stream:
                stream.write('{"role":"assistant","content":')
            context, resumed = store.resume("tail")
            self.assertEqual(context.messages(), [{"role": "user", "content": "old"}])
            model = FakeModel([{"role": "assistant", "content": "ok"}])
            result = InteractiveAgent(model, {}, context).run("new", resumed=resumed)
            self.assertEqual(result["content"], "ok")
            self.assertEqual(model.requests[0][0], {"role": "user", "content": "old"})

    def test_corrupt_interior_record_is_not_silently_dropped(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            context, _ = store.create("middle")
            context.path.write_text('{"role":"user","content":"first"}\nnot-json\n{"role":"user","content":"last"}\n')
            with self.assertRaises((ValueError, json.JSONDecodeError)):
                store.resume("middle")

    def test_text_only_history_is_continued_in_order(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(directory)
            context, _ = store.create("plain")
            self._write(context.path, [{"role": "user", "content": "old"}, {"role": "assistant", "content": "answer"}])
            context, resumed = store.resume("plain")
            model = FakeModel([{"role": "assistant", "content": "new answer"}])
            InteractiveAgent(model, {}, context).run("new question", resumed=resumed)
            self.assertEqual(model.requests[0], [
                {"role": "user", "content": "old"},
                {"role": "assistant", "content": "answer"},
                {"role": "user", "content": "new question"},
            ])


if __name__ == "__main__":
    unittest.main()
