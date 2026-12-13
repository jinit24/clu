import unittest
from store.cart import line_total

class TestPublic(unittest.TestCase):
    def test_line(self):
        self.assertEqual(line_total(100, 2), 200)

if __name__ == "__main__":
    unittest.main()
