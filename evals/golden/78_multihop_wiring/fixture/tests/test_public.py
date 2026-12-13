import unittest
from api.checkout import checkout

class TestPublic(unittest.TestCase):
    def test_ten_dollars(self):
        self.assertEqual(checkout({"dollars": 10}), {"charged_cents": 1000})

if __name__ == "__main__":
    unittest.main()
