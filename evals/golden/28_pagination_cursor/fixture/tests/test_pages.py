import unittest
from pages import paginate

class TestPages(unittest.TestCase):
    def test_pages(self):
        data = list(range(5))
        p1 = paginate(data, 0, 2)
        self.assertEqual(p1["items"], [0, 1])
        p2 = paginate(data, p1["next_cursor"], 2)
        self.assertEqual(p2["items"], [2, 3])
        p3 = paginate(data, p2["next_cursor"], 2)
        self.assertEqual(p3["items"], [4])
        self.assertIsNone(p3["next_cursor"])

if __name__ == "__main__":
    unittest.main()
