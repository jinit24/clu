import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from app.config import load_config
from app.parser import parse_ints

class TestHidden(unittest.TestCase):
    def test_boolish(self):
        self.assertEqual(load_config("x=True\ny=no"), {"x": True, "y": False})

    def test_parse_ints(self):
        self.assertEqual(parse_ints("1,2,3"), [1, 2, 3])
        with self.assertRaises(ValueError):
            parse_ints("1,,3")

if __name__ == "__main__":
    unittest.main()
