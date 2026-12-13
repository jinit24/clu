import unittest
from emailok import is_valid_email

class TestEmail(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(is_valid_email("a.b+c@example.com"))

    def test_bad(self):
        self.assertFalse(is_valid_email("a@b"))
        self.assertFalse(is_valid_email("a b" + "@c.com"))
        self.assertFalse(is_valid_email("@x.com"))

if __name__ == "__main__":
    unittest.main()
