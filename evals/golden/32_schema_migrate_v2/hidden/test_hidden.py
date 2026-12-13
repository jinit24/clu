import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from storage import load, save

class TestHidden(unittest.TestCase):
    def test_v1_load(self):
        self.assertEqual(load({"name": "x"}), {"user": {"name": "x"}})

    def test_save_is_v2(self):
        self.assertEqual(save({"user": {"name": "y"}}), {"user": {"name": "y"}})

if __name__ == "__main__":
    unittest.main()
