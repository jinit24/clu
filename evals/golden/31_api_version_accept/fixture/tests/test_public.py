import unittest
from httpneg import negotiate

class TestPublic(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(
            negotiate("application/json", ["application/json", "text/plain"]),
            "application/json",
        )

if __name__ == "__main__":
    unittest.main()
