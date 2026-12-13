import unittest
from fits import normalize_exponent

class TestFits(unittest.TestCase):
    def test_replace(self):
        self.assertEqual(normalize_exponent("1.2E+03"), "1.2D+03")

if __name__ == "__main__":
    unittest.main()
