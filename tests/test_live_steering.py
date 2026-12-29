import io
import unittest
from unittest.mock import patch

from clu.agents.interactive import StdinSteer


class LiveSteeringTests(unittest.TestCase):
    def source(self, **kwargs):
        with patch.object(StdinSteer, "_read"):
            return StdinSteer(stream=io.StringIO(), **kwargs)

    def test_inspection_runs_immediately_and_is_not_forwarded_or_interrupting(self):
        seen = []
        source = self.source(local_command=seen.append)
        for command in ("/status", "/diff", "/details 3", "/effort deep"):
            source._submit(command)
        self.assertEqual(seen, ["/status", "/diff", "/details 3", "/effort deep"])
        self.assertFalse(source.interrupt_event.is_set())
        self.assertEqual(source.drain(), [])

    def test_follow_up_is_editable_then_applied_once_without_cancellation(self):
        source = self.source()
        source._submit("review the tests")
        source._submit("another follow-up")
        self.assertEqual(source.pending(), [(1, "review the tests"), (2, "another follow-up")])
        with patch("sys.stderr", new_callable=io.StringIO):
            source._submit("/queue edit 1 check the resume tests")
            source._submit("/queue remove 2")
        self.assertFalse(source.interrupt_event.is_set())
        self.assertEqual(source.drain(), ["check the resume tests"])
        self.assertEqual(source.drain(), [])

    def test_explicit_redirect_interrupts_and_has_priority(self):
        source = self.source()
        source._submit("queued")
        source._submit("/steer now check the restart first")
        self.assertTrue(source.interrupt_event.is_set())
        self.assertEqual(source.drain(), ["check the restart first"])
        self.assertEqual(source.drain(), ["queued"])

    def test_raw_arrow_and_utf8_edit_the_draft_without_interrupting(self):
        import os
        import pty
        import select
        import termios
        import time

        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with os.fdopen(slave, "r", encoding="utf-8") as input_stream:
            source = StdinSteer(stream=input_stream, prompt_stream=io.StringIO())
            try:
                end = time.monotonic() + 1
                while termios.tcgetattr(slave)[3] & termios.ICANON and time.monotonic() < end:
                    time.sleep(0.01)
                os.write(master, "téa".encode() + b"\x1b[D" + b"m\r")
                end = time.monotonic() + 1
                while not source.pending() and time.monotonic() < end:
                    select.select([], [], [], 0.01)
                self.assertFalse(source.interrupt_event.is_set())
                self.assertEqual(source.drain(), ["téma"])
            finally:
                source.close()
            self.assertTrue(termios.tcgetattr(slave)[3] & termios.ICANON)

    def test_local_status_and_queued_followup_do_not_stop_a_live_shell_command(self):
        import tempfile
        import threading
        import time
        from pathlib import Path

        from clu.agents.interactive import InteractiveAgent
        from clu.tools import BashTool

        results = []
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            class Model:
                calls = 0
                def call(self, messages, **kwargs):
                    self.calls += 1
                    if self.calls == 1:
                        command = "touch started; until test -f release; do sleep .02; done; touch finished"
                        return {"role": "assistant", "tool_calls": [{"name": "bash", "args": {"command": command}}]}
                    self.followups = [m["content"] for m in messages if m.get("role") == "user"]
                    return {"role": "assistant", "content": "Complete."}

            model = Model()
            agent = InteractiveAgent(model, [BashTool(cwd=folder)], effort="quick")
            out = io.StringIO()
            source = self.source(local_command=agent.run_local_command)
            runner = threading.Thread(target=lambda: agent.run("Run the check", source=source, on_result=results.append), daemon=True)
            with patch("sys.stderr", out):
                runner.start()
                try:
                    end = time.monotonic() + 2
                    while not (root / "started").exists() and time.monotonic() < end:
                        time.sleep(0.01)
                    self.assertTrue((root / "started").exists())
                    source._submit("/status")
                    self.assertIn("working", out.getvalue())
                    source._submit("After that, record the result.")
                    self.assertFalse(source.interrupt_event.is_set())
                    self.assertFalse((root / "finished").exists())
                    (root / "release").touch()
                    end = time.monotonic() + 2
                    while not results and time.monotonic() < end:
                        time.sleep(0.01)
                    self.assertTrue((root / "finished").exists())
                    self.assertEqual(model.followups.count("After that, record the result."), 1)
                    self.assertNotIn("/status", model.followups)
                finally:
                    (root / "release").touch()
                    source._submit("/exit")
                    runner.join(timeout=2)

    def test_diff_uses_the_configured_workspace_even_from_another_directory(self):
        import subprocess
        import tempfile
        from pathlib import Path

        from clu.agents.interactive import InteractiveAgent
        from clu.tools import BashTool

        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            Path(folder, "workspace-only.txt").touch()
            agent = InteractiveAgent(None, [BashTool(cwd=folder)])
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                agent._run_git_diff()
            self.assertIn("workspace-only.txt", err.getvalue())
