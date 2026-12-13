import unittest
from shop.cart import total

class TestPublic(unittest.TestCase):
    def test_total_smoke(self):
        # Weak public suite on purpose (sweep-style).
        self.assertGreaterEqual(total([1]), 1)

if __name__ == "__main__":
    unittest.main()
