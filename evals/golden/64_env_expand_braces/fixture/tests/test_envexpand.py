import unittest
from envexpand import expand

class TestExpand(unittest.TestCase):
    def test_expand(self):
        self.assertEqual(expand("hi ${USER}!", {"USER": "ada"}), "hi ada!")

    def test_missing(self):
        self.assertEqual(expand("${NOPE}-x", {}), "-x")

    def test_no_bare(self):
        self.assertEqual(expand("hi $USER", {"USER": "ada"}), "hi $USER")

if __name__ == "__main__":
    unittest.main()
