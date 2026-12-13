import unittest
from report import summary

class TestReport(unittest.TestCase):
    def test_avg(self):
        self.assertEqual(summary([2, 4, 6]), {"avg": 4, "avg2": 4})

if __name__ == "__main__":
    unittest.main()
