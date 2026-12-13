import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from wcs import transform

class TestHidden(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(transform([], []), ([], []))

if __name__ == "__main__":
    unittest.main()
