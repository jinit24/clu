import unittest
from crdt import GCounter

class TestCrdt(unittest.TestCase):
    def test_merge(self):
        a = GCounter(); a.inc("r1", 2)
        b = GCounter(); b.inc("r1", 5); b.inc("r2", 1)
        a.merge(b)
        b.merge(a)
        self.assertEqual(a.value(), 6)
        self.assertEqual(b.value(), 6)
        a.merge(b)
        self.assertEqual(a.value(), 6)

if __name__ == "__main__":
    unittest.main()
