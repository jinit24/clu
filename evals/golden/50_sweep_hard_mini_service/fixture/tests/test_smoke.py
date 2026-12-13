import unittest
from svc.router import match

class TestSmoke(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(match([("/health", "h")], "/health"), "h")

if __name__ == "__main__":
    unittest.main()
