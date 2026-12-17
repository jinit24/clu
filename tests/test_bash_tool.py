import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.tools import BashTool


class BashToolTest(unittest.TestCase):
    def test_call_truncates_stdout_past_the_output_limit(self):
        tool = BashTool(max_output_chars=8)

        result = tool.call({"command": "printf '0123456789'"})

        self.assertEqual(result["exit_code"], 0)
        self.assertTrue(result["truncated"])
        self.assertTrue(result["stdout"].startswith("01234567"))
        self.assertIn("omitted 2 chars", result["stdout"])
        self.assertIn("truncated at 8 chars", result["stdout"])
        self.assertIn("specific files", result["stdout"])

    def test_schema_states_the_output_limit_on_the_command(self):
        tool = BashTool(max_output_chars=1000)

        description = tool.schema["description"]
        command = tool.schema["parameters"]["properties"]["command"]["description"]

        self.assertIn("1000", description)
        self.assertIn("1000", command)
        self.assertIn("Do not list or print a whole tree", command)

    def test_timeout_truncates_partial_stdout(self):
        tool = BashTool(timeout_seconds=1, max_output_chars=4)

        result = tool.call({"command": "printf '0123456789'; sleep 3"})

        self.assertTrue(result["timed_out"])
        self.assertTrue(result["truncated"])
        self.assertTrue(result["stdout"].startswith("0123"))
        self.assertIn("omitted 6 chars", result["stdout"])

    def test_call_runs_command_and_returns_output(self):
        tool = BashTool()

        result = tool.call({"command": "printf hello"})

        self.assertEqual(result["command"], "printf hello")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["stdout"], "hello")
        self.assertEqual(result["stderr"], "")
        self.assertFalse(result["timed_out"])

    def test_call_returns_nonzero_exit_code(self):
        tool = BashTool()

        result = tool.call({"command": "exit 7"})

        self.assertEqual(result["exit_code"], 7)
        self.assertFalse(result["timed_out"])

    def test_timeout_returns_text_not_bytes(self):
        tool = BashTool(timeout_seconds=1)

        result = tool.call({"command": "printf 'hello\\n'; sleep 3"})

        self.assertTrue(result["timed_out"])
        self.assertIsInstance(result["stdout"], str)
        self.assertIsInstance(result["stderr"], str)
        self.assertIn("hello", result["stdout"])

    def test_debug_trace_explains_timeout_bytes(self):
        trace = io.StringIO()
        tool = BashTool(timeout_seconds=1, debug=True, debug_stream=trace)

        result = tool.call({"command": "printf 'hello\\n'; sleep 3"})

        text = trace.getvalue()
        self.assertIn("TimeoutExpired", text)
        self.assertIn("bytes", text)
        self.assertIn("str", text)
        self.assertIsInstance(result["stdout"], str)
        self.assertIn("hello", result["stdout"])

    def test_binary_stdout_is_text(self):
        tool = BashTool()

        result = tool.call({"command": "printf '\\200'"})

        self.assertIsInstance(result["stdout"], str)
        self.assertEqual(result["exit_code"], 0)

    def test_call_exposes_current_python_on_path(self):
        tool = BashTool()
        python_dir = str(Path(sys.executable).parent)
        path_without_python = os.pathsep.join(
            entry for entry in os.environ.get("PATH", "").split(os.pathsep)
            if entry and entry != python_dir
        )

        with patch.dict(os.environ, {"PATH": path_without_python}):
            result = tool.call({"command": "python -c 'print(\"ok\")'"})

        self.assertEqual(result["exit_code"], 0, result["stderr"])
        self.assertEqual(result["stdout"], "ok\n")

    def test_refuses_to_delete_the_session_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / ".clu" / "sessions" / "keep.txt"
            marker.parent.mkdir(parents=True)
            marker.write_text("keep")
            home = root / "home"
            (home / ".clu").mkdir(parents=True)
            (home / ".clu" / "keep.txt").write_text("keep")
            session = root / "session.jsonl"
            session.write_text("x")
            tool = BashTool(cwd=str(root), session_path=str(session))

            with patch.dict(os.environ, {"HOME": str(home)}):
                removed = tool.call({"command": "rm -rf .clu .gitignore.tmp"})
                home_hit = tool.call({"command": "rm -rf ~/.clu"})
                session_hit = tool.call({"command": f"rm -f {session}"})

            self.assertEqual(removed["exit_code"], 1)
            self.assertIn("Do not retry", removed["stderr"])
            self.assertTrue(marker.is_file())
            self.assertEqual(home_hit["exit_code"], 1)
            self.assertTrue((home / ".clu" / "keep.txt").is_file())
            self.assertEqual(session_hit["exit_code"], 1)
            self.assertTrue(session.is_file())
            self.assertEqual(tool.call({"command": "printf ok"})["stdout"], "ok")

    def test_on_output_receives_stdout_and_stderr_lines(self):
        lines = []
        tool = BashTool()
        tool.on_output = lambda stream, line: lines.append((stream, line))

        result = tool.call({"command": "printf 'one\\ntwo\\n'; printf 'err\\n' >&2"})

        self.assertEqual(result["stdout"], "one\ntwo\n")
        self.assertEqual(result["stderr"], "err\n")
        self.assertIn(("stdout", "one\n"), lines)
        self.assertIn(("stdout", "two\n"), lines)
        self.assertIn(("stderr", "err\n"), lines)

    def test_on_output_timeout_returns_text(self):
        lines = []
        tool = BashTool(timeout_seconds=1)
        tool.on_output = lambda stream, line: lines.append(line)

        result = tool.call({"command": "printf 'hello\\n'; sleep 5"})

        self.assertTrue(result["timed_out"])
        self.assertIsNone(result["exit_code"])
        self.assertIsInstance(result["stdout"], str)
        self.assertIn("hello", result["stdout"])
        self.assertTrue(any("hello" in line for line in lines))


    def test_interrupt_event_stops_running_process(self):
        import threading
        import time

        tool = BashTool(timeout_seconds=5)
        tool.interrupt_event = threading.Event()
        timer = threading.Timer(0.15, tool.interrupt_event.set)
        timer.start()
        started = time.monotonic()
        result = tool.call({"command": "sleep 10"})
        timer.join()

        self.assertTrue(result["interrupted"])
        self.assertLess(time.monotonic() - started, 3)


if __name__ == "__main__":
    unittest.main()
