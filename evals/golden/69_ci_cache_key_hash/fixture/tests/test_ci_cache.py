import hashlib
import unittest
from ci_cache import cache_key

class TestCiCache(unittest.TestCase):
    def test_key(self):
        text = "pytest>=8\n"
        expect = "linux-pip-" + hashlib.sha256(text.encode()).hexdigest()[:12]
        self.assertEqual(cache_key("linux", text), expect)

if __name__ == "__main__":
    unittest.main()
