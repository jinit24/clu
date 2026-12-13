import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.crashes import format_lesson, latest_unread, record_crash


class CrashLogTest(unittest.TestCase):
    def test_latest_unread_crash_is_hidden_after_it_is_read(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"CLU_CRASHES_DIR": directory}):
                event = record_crash(
                    tool="bash",
                    command="rm -rf .clu",
                    error="FileNotFoundError: session gone",
                    traceback="trace",
                    cwd=directory,
                    session="/tmp/session.jsonl",
                )
                self.assertEqual(latest_unread(directory)["id"], event["id"])
                lesson = format_lesson(event)
                from clu.crashes import mark_read

                mark_read(event["id"])
                self.assertIsNone(latest_unread(directory))

            self.assertEqual(
                lesson,
                "\n".join(
                    [
                        "A previous tool call crashed this session. Repair the cause and do not repeat the command.",
                        "tool: bash",
                        "command: rm -rf .clu",
                        "error: FileNotFoundError: session gone",
                    ]
                ),
            )
            self.assertTrue((Path(directory) / "events.jsonl").is_file())
