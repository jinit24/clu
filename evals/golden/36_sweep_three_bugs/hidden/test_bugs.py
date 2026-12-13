import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from lib.mathops import mean
from lib.textops import slug
from lib.listops import chunk

class TestBugs(unittest.TestCase):
    def test_mean(self):
        self.assertEqual(mean([2, 4]), 3)

    def test_slug(self):
        self.assertEqual(slug(" Hello World "), "hello-world")

    def test_chunk(self):
        with self.assertRaises(ValueError):
            chunk([1, 2, 3], 0)

if __name__ == "__main__":
    unittest.main()
