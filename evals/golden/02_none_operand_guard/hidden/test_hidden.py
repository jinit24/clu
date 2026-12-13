import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from masks import Obj, merge_mask

class TestHidden(unittest.TestCase):
    def test_right_none_mask(self):
        self.assertEqual(merge_mask(Obj([True, False]), Obj(None)), [True, False])

if __name__ == "__main__":
    unittest.main()
