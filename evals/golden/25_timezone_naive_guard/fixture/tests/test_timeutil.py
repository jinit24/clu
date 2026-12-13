import unittest
from datetime import datetime, timezone
from timeutil import is_after

class TestTime(unittest.TestCase):
    def test_naive(self):
        self.assertTrue(is_after(datetime(2020, 2, 1), datetime(2020, 1, 1)))

    def test_mixed(self):
        aware = datetime(2020, 1, 1, tzinfo=timezone.utc)
        naive = datetime(2020, 1, 2)
        with self.assertRaises(TypeError):
            is_after(aware, naive)

if __name__ == "__main__":
    unittest.main()
