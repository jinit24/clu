import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from numbers_kit import parse_int, to_int
import numbers_kit

class TestHidden(unittest.TestCase):
    def test_alias(self):
        self.assertEqual(to_int("2_0"), 20)
        self.assertIs(parse_int, to_int)

    def test_all(self):
        self.assertEqual(set(numbers_kit.__all__), {"parse_int", "to_int"})

    def test_plain(self):
        self.assertEqual(parse_int("42"), 42)

if __name__ == "__main__":
    unittest.main()
