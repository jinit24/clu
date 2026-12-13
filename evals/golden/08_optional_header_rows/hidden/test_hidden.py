import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from table import format_table

class TestHidden(unittest.TestCase):
    def test_headers(self):
        self.assertEqual(
            format_table(["1", "2"], header_rows=["name", "unit"]),
            "name\nunit\n1\n2",
        )

if __name__ == "__main__":
    unittest.main()
