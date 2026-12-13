import unittest
from email.utils import formatdate
from http_retry import retry_after_seconds

class TestRetryAfter(unittest.TestCase):
    def test_delta(self):
        self.assertEqual(retry_after_seconds("12", 1000), 12)

    def test_date(self):
        hdr = formatdate(timeval=1010, usegmt=True)
        self.assertEqual(retry_after_seconds(hdr, 1000), 10)

    def test_bad(self):
        with self.assertRaises(ValueError):
            retry_after_seconds("nope", 0)

if __name__ == "__main__":
    unittest.main()
