import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from api.checkout import checkout
from payments.charge import charge

class TestHidden(unittest.TestCase):
    def test_leaf_ok(self):
        self.assertEqual(charge(50), 50)

    def test_fractional(self):
        self.assertEqual(checkout({"dollars": 10.5}), {"charged_cents": 1050})

if __name__ == "__main__":
    unittest.main()
