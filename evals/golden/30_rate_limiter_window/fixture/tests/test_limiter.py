import unittest
from limiter import RateLimiter

class TestLimiter(unittest.TestCase):
    def test_window(self):
        rl = RateLimiter(2, 10)
        self.assertTrue(rl.allow(0))
        self.assertTrue(rl.allow(1))
        self.assertFalse(rl.allow(2))
        self.assertTrue(rl.allow(11))

if __name__ == "__main__":
    unittest.main()
