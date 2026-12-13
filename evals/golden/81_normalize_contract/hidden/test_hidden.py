import sys
import unicodedata
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from textnorm import normalize

class TestHidden(unittest.TestCase):
    def test_collapse(self):
        self.assertEqual(normalize("a \t  b"), "a b")

    def test_nfc(self):
        # cafe + combining accent vs precomposed
        decomposed = "cafe\u0301"
        self.assertEqual(normalize(decomposed), unicodedata.normalize("NFC", decomposed))

if __name__ == "__main__":
    unittest.main()
