import unittest
from unittest.mock import patch

from clu.resilience import (
    backoff_delay_sec,
    call_with_retries,
    is_fatal_api_error,
    is_recoverable_error,
    is_transient_error,
    nudge_for_error,
    recoverable_error_kind,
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

    def test_spend_limit_does_not_use_retry_budget(self):
        class RateLimitError(Exception):
            status_code = 429
            body = {"code": "api_key_spend_limit_exceeded"}

        calls = []

        def request():
            calls.append(1)
            raise RateLimitError("request rejected")

        with patch("clu.resilience.time.sleep"), self.assertRaises(RateLimitError):
            call_with_retries(request, max_attempts=5)
        self.assertEqual(len(calls), 1)
        self.assertFalse(is_recoverable_error(RateLimitError()))

    def test_classifies_recoverable_and_fatal_api_errors(self):
        class BadRequestError(Exception):
            status_code = 400

        class AuthenticationError(Exception):
            status_code = 401

        cyber = BadRequestError(
            "Error code: 400 - This content was flagged for possible cybersecurity risk. "
            "If this seems wrong, try rephrasing your request. Apply for Daybreak access."
        )
        content = BadRequestError(
            "Error code: 400 - Your request was rejected due to content_filter / usage policies."
        )
        context = BadRequestError("Error code: 400 - context_length_exceeded: prompt is too long")
        generic_400 = BadRequestError("Error code: 400 - invalid prompt shape from prior turn")
        schema = BadRequestError("Error code: 400 - invalid_json_schema in tools")
        auth = AuthenticationError("invalid_api_key")
        permanent = ValueError("simulated permanent model error")

        self.assertTrue(is_recoverable_error(cyber))
        self.assertEqual(recoverable_error_kind(cyber), "cyber_policy")
        self.assertTrue(is_recoverable_error(content))
        self.assertEqual(recoverable_error_kind(content), "content_policy")
        self.assertTrue(is_recoverable_error(context))
        self.assertEqual(recoverable_error_kind(context), "context_length")
        self.assertTrue(is_recoverable_error(generic_400))
        self.assertTrue(is_recoverable_error(TimeoutError("still timing out")))
        self.assertFalse(is_recoverable_error(schema))
        self.assertTrue(is_fatal_api_error(auth))
        self.assertFalse(is_recoverable_error(auth))
        self.assertFalse(is_recoverable_error(permanent))

        nudge = nudge_for_error(cyber, stage="model")
        self.assertIn("cyber/safety policy", nudge)
        self.assertIn("rephrase", nudge.lower())
        self.assertIn("cybersecurity risk", nudge)


if __name__ == "__main__":
    unittest.main()
