import tempfile
import unittest
from paths import safe_join

class TestPaths(unittest.TestCase):
    def test_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = safe_join(tmp, "a.txt")
            self.assertTrue(p.endswith("a.txt"))

    def test_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                safe_join(tmp, "../etc/passwd")

if __name__ == "__main__":
    unittest.main()
