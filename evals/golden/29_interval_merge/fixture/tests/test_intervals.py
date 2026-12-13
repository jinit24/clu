import unittest
from intervals import merge_intervals

class TestIntervals(unittest.TestCase):
    def test_merge(self):
        self.assertEqual(
            merge_intervals([[1, 3], [2, 6], [8, 10], [15, 18]]),
            [[1, 6], [8, 10], [15, 18]],
        )

    def test_touching(self):
        self.assertEqual(merge_intervals([[1, 2], [2, 3]]), [[1, 3]])

if __name__ == "__main__":
    unittest.main()
