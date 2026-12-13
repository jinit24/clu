import unittest
from money import apply_discount_cents

class TestMoney(unittest.TestCase):
    def test_ten(self):
        self.assertEqual(apply_discount_cents(1000, 10), 900)

    def test_float_trap(self):
        # Float path yields 0; integer/half-up cents must yield 1.
        self.assertEqual(apply_discount_cents(1, 10), 1)

if __name__ == "__main__":
    unittest.main()
