import unittest
from auth.tokens import format_token, parse_token

class TestPublic(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_token(format_token("ada"))["user"], "ada")

if __name__ == "__main__":
    unittest.main()
