import unittest
from client import request

class TestPublic(unittest.TestCase):
    def test_default(self):
        self.assertEqual(request(), {"timeout_ms": 5000})

    def test_override(self):
        self.assertEqual(request(100), {"timeout_ms": 100})

if __name__ == "__main__":
    unittest.main()
