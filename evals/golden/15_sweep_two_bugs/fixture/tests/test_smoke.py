import unittest
from pkg.mathx import clamp

class TestSmoke(unittest.TestCase):
    def test_clamp_high(self):
        self.assertEqual(clamp(5, 0, 3), 3)

if __name__ == "__main__":
    unittest.main()
