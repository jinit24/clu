import unittest
from masks import Obj, merge_mask

class TestMasks(unittest.TestCase):
    def test_both(self):
        self.assertEqual(merge_mask(Obj([True, False]), Obj([False, False])), [True, False])

if __name__ == "__main__":
    unittest.main()
