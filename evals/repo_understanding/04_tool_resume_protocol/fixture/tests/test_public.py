import tempfile
import unittest
from pathlib import Path
from clu.context.jsonl import JsonlContext


class PublicTests(unittest.TestCase):
    def test_plain_messages_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chat.jsonl"
            context = JsonlContext(path)
            context.add({"role": "user", "content": "hello"})
            loaded = JsonlContext(path, resume=True)
            self.assertEqual(loaded.messages(), [{"role": "user", "content": "hello"}])


if __name__ == "__main__":
    unittest.main()
