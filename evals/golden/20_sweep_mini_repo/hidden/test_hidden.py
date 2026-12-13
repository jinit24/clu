import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from shop.cart import total
from shop.tax import with_tax

class TestHidden(unittest.TestCase):
    def test_total(self):
        self.assertEqual(total([10, 20]), 30)

    def test_tax(self):
        self.assertAlmostEqual(with_tax(100, 0.1), 110.0)

if __name__ == "__main__":
    unittest.main()
