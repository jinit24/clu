import unittest
from pointer import get_pointer

class TestPointer(unittest.TestCase):
    def test_nested(self):
        doc = {"a": {"b": 1}}
        self.assertEqual(get_pointer(doc, "/a/b"), 1)

    def test_escape(self):
        doc = {"a/b": 2, "c~d": 3}
        self.assertEqual(get_pointer(doc, "/a~1b"), 2)
        self.assertEqual(get_pointer(doc, "/c~0d"), 3)

if __name__ == "__main__":
    unittest.main()
