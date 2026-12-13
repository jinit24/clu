import unittest
from cors import cors_origin

class TestCors(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(
            cors_origin("https://app.example.com", ["https://app.example.com"]),
            "https://app.example.com",
        )

    def test_reject_lookalike(self):
        self.assertIsNone(
            cors_origin(
                "https://app.example.com.evil.com",
                ["https://app.example.com"],
            )
        )

if __name__ == "__main__":
    unittest.main()
