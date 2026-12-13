import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from httpneg import negotiate

class TestHidden(unittest.TestCase):
    def test_q(self):
        self.assertEqual(
            negotiate(
                "text/plain;q=0.5, application/json;q=0.9",
                ["text/plain", "application/json"],
            ),
            "application/json",
        )

    def test_none(self):
        self.assertIsNone(negotiate("image/png", ["application/json"]))

if __name__ == "__main__":
    unittest.main()
