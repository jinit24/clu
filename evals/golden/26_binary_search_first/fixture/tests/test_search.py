import unittest
from search import first_index

class TestSearch(unittest.TestCase):
    def test_first(self):
        self.assertEqual(first_index([1, 2, 2, 2, 3], 2), 1)

    def test_missing(self):
        self.assertEqual(first_index([1, 3, 5], 2), -1)

if __name__ == "__main__":
    unittest.main()
