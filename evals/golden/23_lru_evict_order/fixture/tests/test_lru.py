import unittest
from lru import LRU

class TestLru(unittest.TestCase):
    def test_get_refreshes(self):
        c = LRU(2)
        c.set("a", 1)
        c.set("b", 2)
        self.assertEqual(c.get("a"), 1)
        c.set("c", 3)
        self.assertIsNone(c.get("b"))
        self.assertEqual(c.get("a"), 1)

if __name__ == "__main__":
    unittest.main()
