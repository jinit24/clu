import unittest
from like import like_match

class TestLike(unittest.TestCase):
    def test_basic(self):
        self.assertTrue(like_match("abc", "a%"))
        self.assertTrue(like_match("abc", "a_c"))

    def test_escape(self):
        self.assertTrue(like_match("a%b", "a\\%b"))
        self.assertFalse(like_match("axb", "a\\%b"))

if __name__ == "__main__":
    unittest.main()
