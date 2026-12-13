import unittest
from retryutil import call_with_retry

class TestPublic(unittest.TestCase):
    def test_success_once(self):
        calls = []
        def fn():
            calls.append(1)
            return "ok"
        self.assertEqual(call_with_retry(fn, retries=3), "ok")
        self.assertEqual(len(calls), 1)

if __name__ == "__main__":
    unittest.main()
