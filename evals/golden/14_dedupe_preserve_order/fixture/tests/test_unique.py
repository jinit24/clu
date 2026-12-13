import unittest
from unique import unique

class TestUnique(unittest.TestCase):
    def test_order(self):
        self.assertEqual(unique(["b", "a", "b", "c", "a"]), ["b", "a", "c"])

if __name__ == "__main__":
    unittest.main()
