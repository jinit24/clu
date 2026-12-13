import unittest
from difffmt import hunk_header

class TestDiff(unittest.TestCase):
    def test_omit_one(self):
        self.assertEqual(hunk_header(3, 1, 5, 2), "@@ -3 +5,2 @@")

    def test_both(self):
        self.assertEqual(hunk_header(1, 3, 1, 3), "@@ -1,3 +1,3 @@")

if __name__ == "__main__":
    unittest.main()
