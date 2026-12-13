import unittest
from cli import parse_args

class TestCli(unittest.TestCase):
    def test_default(self):
        self.assertIs(parse_args(["."])["verbose"], False)

    def test_flag(self):
        self.assertIs(parse_args(["--verbose", "x"])["verbose"], True)

if __name__ == "__main__":
    unittest.main()
