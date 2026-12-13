import unittest
from app.config import load_config

class TestSmoke(unittest.TestCase):
    def test_config(self):
        self.assertEqual(load_config("a=1"), {"a": "1"})

if __name__ == "__main__":
    unittest.main()
