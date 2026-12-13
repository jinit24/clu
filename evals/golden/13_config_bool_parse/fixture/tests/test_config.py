import unittest
from config import parse_bool

class TestConfig(unittest.TestCase):
    def test_true(self):
        self.assertIs(parse_bool("YES"), True)

    def test_false(self):
        self.assertIs(parse_bool("0"), False)

    def test_bad(self):
        with self.assertRaises(ValueError):
            parse_bool("maybe")

if __name__ == "__main__":
    unittest.main()
