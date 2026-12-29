import io
import os
import pty
import tempfile
import unittest
from pathlib import Path

from clu.agents.base_agent import BaseAgent
from clu.run.display import TerminalDisplay, attach_display, render_rich_text


class TimelineTests(unittest.TestCase):
    def test_mixed_markdown_wraps_cells_without_losing_the_end(self):
        source = (
            "Results follow.\n\n"
            "| Check | Outcome |\n| --- | --- |\n"
            "| Resume | A longer value that must stay readable |\n\n"
            "No other changes."
        )
        text = render_rich_text(source, color=False, width=29)
        self.assertIn("Results follow.", text)
        self.assertIn("No other changes.", text)
        self.assertIn("readable", text)
        self.assertNotIn("--- |", text)
        self.assertTrue(all(len(line) <= 29 for line in text.splitlines()))

    def test_width_reads_the_actual_terminal(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with os.fdopen(slave, "w") as stream:
            import fcntl
            import struct
            import termios
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 67, 0, 0))
            self.assertEqual(TerminalDisplay(stream)._width(), 67)

    def test_successful_stderr_does_not_display_as_error(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream)
        display.on_tool_call({"name": "bash", "args": {"command": "python -m unittest"}})
        display.on_tool("bash", {}, {"stderr": "Ran 2 tests: OK", "exit_code": 0})
        self.assertNotIn("Tool error", stream.getvalue())

    def test_model_intent_becomes_one_step_and_can_be_reopened(self):
        from clu.run.timeline import TimelineDisplay

        class Model:
            replies = iter([
                {"role": "assistant", "content": "Read the fixture files to trace resume.",
                 "tool_calls": [{"name": "read", "args": {"file": name}} for name in ("a.py", "b.py")]},
                {"role": "assistant", "content": "Fixture inspected."},
            ])
            def call(self, messages, **kwargs):
                return next(self.replies)

        class Reader:
            name = "read"
            schema = {"type": "function", "name": "read"}
            def call(self, args):
                return {"ok": True, "value": args["file"]}

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "session.jsonl")
            stream = io.StringIO()
            display = TimelineDisplay(stream)
            display.bind_session(path)
            agent = BaseAgent(Model(), [Reader()], effort="normal")
            attach_display(agent, display)
            self.assertEqual(agent.run("Inspect the fixtures")["content"], "Fixture inspected.")
            transcript = stream.getvalue()
            self.assertEqual(transcript.count("Read the fixture files to trace resume."), 1)
            self.assertIn("2 actions completed", transcript)
            self.assertNotIn("Context sent", transcript)
            reopened = TimelineDisplay(io.StringIO())
            reopened.bind_session(path, resume=True)
            self.assertIn("Read the fixture files to trace resume.", reopened.stream.getvalue())
            reopened.show_details("1")
            self.assertIn("a.py", reopened.stream.getvalue())

    def test_streamed_public_intent_arrives_before_the_tool_and_never_for_final_answer(self):
        from clu.models.openai import OpenAIModel

        seen = []
        class Responses:
            def create(self, **kwargs):
                self.assert_request(kwargs)
                yield {"type": "response.output_text.done", "text": "Check resume behavior."}
                yield {"type": "response.output_item.added", "output_index": 1,
                       "item": {"type": "function_call", "name": "bash", "call_id": "call_1"}}
                yield {"type": "response.output_text.done", "text": "This is a final answer."}
                yield {"type": "response.completed", "response": {"output_text": "Finished."}}

            @staticmethod
            def assert_request(kwargs):
                assert kwargs["stream"] is True
                assert "on_step_intent" not in kwargs

        client = type("Client", (), {"responses": Responses()})()
        model = OpenAIModel("test", client=client)
        model.call([{"role": "user", "content": "Test resume"}],
                   on_step_intent=lambda value: seen.append(("intent", value)),
                   on_tool_call=lambda value: seen.append(("tool", value["name"])))
        self.assertEqual(seen, [("intent", "Check resume behavior."), ("tool", "bash")])

    def test_open_details_show_live_command_and_tool_status_can_be_structured(self):
        from clu.run.timeline import TimelineDisplay
        display = TimelineDisplay(io.StringIO())
        display.begin_model("normal")
        display.begin_step({"tool_calls": [{"name": "bash", "args": {"command": "printf running"}}]})
        display.on_tool_output("stdout", "running")
        display.show_details("1")
        self.assertIn("printf running", display.stream.getvalue())
        display.end_step([{"name": "process", "content": {"ok": True, "status": {"ready": True}}}])

    def test_model_only_interruption_is_reopened_as_a_stopped_step(self):
        from clu.run.timeline import TimelineDisplay
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "session.jsonl")
            display = TimelineDisplay(io.StringIO())
            display.bind_session(path)
            display.begin_model("normal")
            display.end_step([], interrupted=True)
            reopened = TimelineDisplay(io.StringIO())
            reopened.bind_session(path, resume=True)
            self.assertIn("Interrupted", reopened.stream.getvalue())

    def test_response_startup_can_be_cancelled(self):
        import threading
        from clu.models.openai import OpenAIModel
        entered, release, stop = threading.Event(), threading.Event(), threading.Event()
        errors = []
        class Responses:
            def create(self, **kwargs):
                entered.set()
                release.wait(2)
                return iter([])
        client = type("Client", (), {"responses": Responses()})()
        model = OpenAIModel("test", client=client)
        def run():
            try:
                model.call([{"role": "user", "content": "test"}], cancel_event=stop)
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            stop.set()
            worker.join(0.4)
            self.assertFalse(worker.is_alive(), "cancelled request still blocks input")
            self.assertIsInstance(errors[0], InterruptedError)
        finally:
            release.set()
            worker.join(1)

    def test_table_preserves_empty_columns_and_escaped_pipe(self):
        source = "| Left | Middle | Right |\n| --- | --- | --- |\n| | a \\| b | |"
        text = render_rich_text(source, color=False, width=36)
        head, row = text.splitlines()
        self.assertEqual(head.index("Middle"), row.index("a | b"))
