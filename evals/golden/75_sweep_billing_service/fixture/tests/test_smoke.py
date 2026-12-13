import unittest
from billing.invoice import line_total

class TestSmoke(unittest.TestCase):
    def test_positive(self):
        self.assertGreater(line_total(1, 100), 0)

if __name__ == "__main__":
    unittest.main()
