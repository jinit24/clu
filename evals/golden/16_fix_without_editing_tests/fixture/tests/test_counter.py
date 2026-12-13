import unittest
from counter import Counter

class TestCounter(unittest.TestCase):
    def test_inc(self):
        c = Counter()
        c.inc()
        self.assertEqual(c.n, 1)

if __name__ == "__main__":
    unittest.main()
