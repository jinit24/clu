import json
import shutil
import tempfile
import unittest
from pathlib import Path

from clu.context.jsonl import JsonlContext


class JsonlContextTest(unittest.TestCase):
    def test_appends_and_resumes_messages(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "session.jsonl"
            context = JsonlContext(path)
            messages = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]
            context.add(*messages)
            self.assertEqual(context.messages(), messages)
            resumed = JsonlContext(path, resume=True)
            self.assertEqual(resumed.messages(), messages)
            self.assertEqual([json.loads(line) for line in path.read_text().splitlines()], messages)

    def test_ignores_only_a_corrupt_final_partial_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.jsonl"
            path.write_text('{"role":"user","content":"kept"}\n{"role":')
            resumed = JsonlContext(path, resume=True)
            self.assertEqual(resumed.messages(), [{"role": "user", "content": "kept"}])
            resumed.add({"role": "assistant", "content": "recovered"})
            self.assertEqual(JsonlContext(path, resume=True).messages(), [
                {"role": "user", "content": "kept"},
                {"role": "assistant", "content": "recovered"},
            ])

    def test_complete_malformed_final_line_is_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.jsonl"
            path.write_text("{bad}\n")
            with self.assertRaises(ValueError):
                JsonlContext(path, resume=True)

    def test_add_restores_the_transcript_after_the_session_directory_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sessions" / "hi.jsonl"
            context = JsonlContext(path)
            context.add({"role": "user", "content": "hi"})
            shutil.rmtree(path.parent)

            context.add({"role": "assistant", "content": "still here"})

            resumed = JsonlContext(path, resume=True)
            self.assertEqual(resumed.messages(), [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "still here"},
            ])

    def test_new_session_replaces_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.jsonl"
            path.write_text('{"role":"user","content":"old"}\n')
            self.assertEqual(JsonlContext(path).messages(), [])
            self.assertEqual(path.read_text(), "")
