import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from catalog import Catalog

class TestHidden(unittest.TestCase):
    def test_preserves_case(self):
        c = Catalog([{"id": "1", "name": "iPhone"}])
        self.assertEqual(c.get("1"), "iPhone")

    def test_search_multi(self):
        c = Catalog([
            {"id": "a", "name": "MacBook Pro"},
            {"id": "b", "name": "mac mini"},
        ])
        self.assertEqual(c.search("MAC"), ["a", "b"])

if __name__ == "__main__":
    unittest.main()
