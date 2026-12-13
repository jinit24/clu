import json
import unittest
from cli import main
from io import StringIO
from unittest import mock

class TestPublic(unittest.TestCase):
    def test_json(self):
        buf = StringIO()
        with mock.patch("sys.stdout", buf):
            self.assertEqual(main(["--value", "3", "--format", "json"]), 0)
        self.assertEqual(json.loads(buf.getvalue()), {"ok": True, "value": 3})

if __name__ == "__main__":
    unittest.main()
