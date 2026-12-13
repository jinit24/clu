import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from pkg.mathx import add, clamp

class TestBugs(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)

    def test_clamp_low(self):
        self.assertEqual(clamp(-1, 0, 3), 0)

if __name__ == "__main__":
    unittest.main()
