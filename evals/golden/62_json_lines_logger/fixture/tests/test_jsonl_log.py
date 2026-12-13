import io
import json
import unittest
from jsonl_log import log_event

class TestJsonl(unittest.TestCase):
    def test_line(self):
        buf = io.StringIO()
        log_event(buf, {"b": 1, "a": 2})
        line = buf.getvalue()
        self.assertTrue(line.endswith("\n"))
        self.assertEqual(json.loads(line), {"a": 2, "b": 1})
        # Compact, sorted keys (matches instruction).
        self.assertEqual(line.strip(), json.dumps({"a": 2, "b": 1}, sort_keys=True, separators=(",", ":")))

if __name__ == "__main__":
    unittest.main()
