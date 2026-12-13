import unittest
from billing import apply_discount

class TestBilling(unittest.TestCase):
    def test_ten_percent(self):
        self.assertEqual(apply_discount(100, 10), 90)

if __name__ == "__main__":
    unittest.main()
