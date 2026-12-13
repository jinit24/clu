import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from store.cart import line_total
from store.discount import apply_percent
from store.stock import in_stock

class TestHidden(unittest.TestCase):
    def test_discount(self):
        self.assertEqual(apply_percent(1000, 10), 900)

    def test_stock_equal_ok(self):
        self.assertTrue(in_stock(5, 5))
        self.assertFalse(in_stock(4, 5))

    def test_line(self):
        self.assertEqual(line_total(50, 3), 150)

if __name__ == "__main__":
    unittest.main()
