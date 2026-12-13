import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from qdp import parse_command

class TestHidden(unittest.TestCase):
    def test_lower(self):
        self.assertEqual(parse_command("read serr 1 2")["cols"], [1, 2])

    def test_mixed(self):
        self.assertEqual(parse_command("Read Serr 3")["cols"], [3])

if __name__ == "__main__":
    unittest.main()
