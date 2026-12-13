import unittest
from wcs import transform

class TestPublic(unittest.TestCase):
    def test_basic(self):
        x, y = transform([2, 4], [1, 1])
        self.assertEqual(x, [0.5, 1.0])

if __name__ == "__main__":
    unittest.main()
