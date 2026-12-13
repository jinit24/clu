import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from counter import Counter

class TestHidden(unittest.TestCase):
    def test_inc_hidden(self):
        c = Counter()
        c.inc()
        c.inc()
        self.assertEqual(c.n, 2)

if __name__ == "__main__":
    unittest.main()
