import os
import tempfile
import unittest
from pathlib import Path
from store import Store

class TestStore(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "db.txt"
            s = Store(p)
            s.set("a", "1")
            self.assertEqual(s.get("a"), "1")

    def test_uses_replace(self):
        # Implementation must call os.replace (atomic on POSIX).
        import store as store_mod
        src = Path(store_mod.__file__).read_text()
        self.assertIn("os.replace", src)

if __name__ == "__main__":
    unittest.main()
