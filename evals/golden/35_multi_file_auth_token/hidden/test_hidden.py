import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from auth.tokens import format_token, verify

class TestHidden(unittest.TestCase):
    def test_verify(self):
        self.assertTrue(verify(format_token("ada")))
        self.assertFalse(verify("ada:nope"))

if __name__ == "__main__":
    unittest.main()
