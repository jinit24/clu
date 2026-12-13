import unittest
from pathlib import Path

class TestDocker(unittest.TestCase):
    def test_user(self):
        text = Path("Dockerfile").read_text()
        self.assertIn("USER app", text)
        self.assertIn("10001", text)
        self.assertIn("WORKDIR /app", text)

if __name__ == "__main__":
    unittest.main()
