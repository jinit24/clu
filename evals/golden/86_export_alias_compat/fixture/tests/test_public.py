import unittest
from numbers_kit import parse_int

class TestPublic(unittest.TestCase):
    def test_underscores(self):
        self.assertEqual(parse_int("1_000"), 1000)

if __name__ == "__main__":
    unittest.main()
