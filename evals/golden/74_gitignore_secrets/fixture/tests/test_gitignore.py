import unittest
from pathlib import Path

class TestGitignore(unittest.TestCase):
    def test_patterns(self):
        text = Path(".gitignore").read_text()
        self.assertIn(".env", text)
        self.assertIn("*.pem", text)
        self.assertIn("secrets/", text)

if __name__ == "__main__":
    unittest.main()
