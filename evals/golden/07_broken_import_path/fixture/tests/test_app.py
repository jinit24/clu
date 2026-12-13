import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from app.main import run

class TestApp(unittest.TestCase):
    def test_run(self):
        self.assertEqual(run(), "hi")

if __name__ == "__main__":
    unittest.main()
