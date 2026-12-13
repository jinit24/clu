import unittest
from util import take_all

class TestUtil(unittest.TestCase):
    def test_take_all(self):
        self.assertEqual(take_all([1, 2, 3]), [1, 2, 3])

if __name__ == "__main__":
    unittest.main()
