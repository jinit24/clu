import unittest
from textnorm import normalize

class TestPublic(unittest.TestCase):
    def test_strip(self):
        self.assertEqual(normalize("  hi  "), "hi")

if __name__ == "__main__":
    unittest.main()
