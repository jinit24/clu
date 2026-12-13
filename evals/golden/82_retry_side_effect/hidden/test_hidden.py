import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from retryutil import call_with_retry

class TestHidden(unittest.TestCase):
    def test_retries_on_error(self):
        calls = []
        def fn():
            calls.append(1)
            if len(calls) < 3:
                raise RuntimeError("fail")
            return "ok"
        self.assertEqual(call_with_retry(fn, retries=5), "ok")
        self.assertEqual(len(calls), 3)

    def test_exhausted(self):
        def fn():
            raise ValueError("x")
        with self.assertRaises(ValueError):
            call_with_retry(fn, retries=2)

if __name__ == "__main__":
    unittest.main()
