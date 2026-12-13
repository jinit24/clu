import unittest
from lib.mathops import clamp01

class TestSmoke(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(clamp01(2), 1)

if __name__ == "__main__":
    unittest.main()
