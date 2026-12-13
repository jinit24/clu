import unittest
from tags import find_version

class TestTags(unittest.TestCase):
    def test_good(self):
        self.assertEqual(find_version("release v1.2.3"), (1, 2, 3))

    def test_no_false_positive(self):
        self.assertIsNone(find_version("release v1X2Y3"))

if __name__ == "__main__":
    unittest.main()
