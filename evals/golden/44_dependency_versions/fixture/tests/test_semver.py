import unittest
from semver import satisfies

class TestSemver(unittest.TestCase):
    def test_caret(self):
        self.assertTrue(satisfies("1.2.3", "^1.2.3"))
        self.assertTrue(satisfies("1.9.0", "^1.2.3"))
        self.assertFalse(satisfies("2.0.0", "^1.2.3"))
        self.assertFalse(satisfies("1.2.2", "^1.2.3"))

    def test_exact(self):
        self.assertTrue(satisfies("1.0.0", "1.0.0"))

if __name__ == "__main__":
    unittest.main()
