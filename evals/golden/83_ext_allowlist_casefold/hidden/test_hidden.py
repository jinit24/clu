import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from uploads import allowed

class TestHidden(unittest.TestCase):
    def test_mixed(self):
        self.assertTrue(allowed("a.JpG", {".jpg"}))

    def test_reject(self):
        self.assertFalse(allowed("a.exe", {".png"}))
        self.assertFalse(allowed("", {".png"}))
        self.assertFalse(allowed("noext", {".png"}))

if __name__ == "__main__":
    unittest.main()
