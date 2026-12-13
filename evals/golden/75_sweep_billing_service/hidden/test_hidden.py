import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from billing.invoice import line_total, invoice_total
from billing.coupons import apply_coupon

class TestHidden(unittest.TestCase):
    def test_line(self):
        self.assertEqual(line_total(3, 199), 597)

    def test_tax(self):
        # 1000 + 2.5% = 1025
        self.assertEqual(invoice_total([(1, 1000)], tax_bps=250), 1025)

    def test_coupon(self):
        self.assertEqual(apply_coupon(1000, "SAVE10"), 900)
        self.assertEqual(apply_coupon(1000, "NOPE"), 1000)

if __name__ == "__main__":
    unittest.main()
