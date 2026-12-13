import unittest
from cookies import build_set_cookie

class TestCookies(unittest.TestCase):
    def test_flags(self):
        c = build_set_cookie("sid", "abc", secure=True)
        self.assertIn("sid=abc", c)
        self.assertIn("HttpOnly", c)
        self.assertIn("SameSite=Lax", c)
        self.assertIn("Secure", c)

if __name__ == "__main__":
    unittest.main()
