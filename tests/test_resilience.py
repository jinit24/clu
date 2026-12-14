import unittest
from unittest.mock import patch

from clu.resilience import (
    backoff_delay_sec,
    call_with_retries,
    is_transient_error,
)


class FakeAPITimeoutError(Exception):
    pass


FakeAPITimeoutError.__name__ = "APITimeoutError"


class ResilienceTest(unittest.TestCase):
    def test_detects_openai_timeout_and_rate_limit(self):
        self.assertTrue(is_transient_error(FakeAPITimeoutError("timeout")))
        self.assertTrue(is_transient_error(TimeoutError("timeout")))

        class RateLimited(Exception):
            status_code = 429

        self.assertTrue(is_transient_error(RateLimited("slow down")))
        self.assertFalse(is_transient_error(ValueError("bad request")))

    def test_backoff_grows_and_caps(self):
        with patch("clu.resilience.random.random", return_value=0.5):
            self.assertEqual(backoff_delay_sec(0, base_delay_sec=1, max_delay_sec=10, jitter=True), 1.0)
            self.assertEqual(backoff_delay_sec(3, base_delay_sec=1, max_delay_sec=10, jitter=True), 8.0)
            self.assertEqual(backoff_delay_sec(10, base_delay_sec=1, max_delay_sec=10, jitter=True), 10.0)

    def test_call_with_retries_recovers(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise FakeAPITimeoutError("boom")
            return "ok"

        with patch("clu.resilience.time.sleep", return_value=None):
            self.assertEqual(call_with_retries(flaky, max_attempts=5, base_delay_sec=0.01), "ok")
        self.assertEqual(calls["n"], 3)

    def test_call_with_retries_does_not_retry_permanent(self):
        calls = {"n": 0}

        def permanent():
            calls["n"] += 1
            raise ValueError("nope")

        with self.assertRaises(ValueError):
            call_with_retries(permanent, max_attempts=5)
        self.assertEqual(calls["n"], 1)


if __name__ == "__main__":
    unittest.main()
