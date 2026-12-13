import unittest
from logging_util import redact

class TestRedact(unittest.TestCase):
    def test_api_key(self):
        self.assertEqual(
            redact("user=ada api_key=sk-live-123 ok"),
            "user=ada api_key=*** ok",
        )

    def test_password_case(self):
        self.assertEqual(redact("Password=hunter2"), "Password=***")

if __name__ == "__main__":
    unittest.main()
