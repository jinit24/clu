import unittest
from retry import next_delay

class TestRetry(unittest.TestCase):
    def test_sequence(self):
        self.assertEqual(next_delay(0), 0.5)
        self.assertEqual(next_delay(1), 1.0)
        self.assertEqual(next_delay(2), 2.0)
        self.assertEqual(next_delay(5), 8.0)

if __name__ == "__main__":
    unittest.main()
