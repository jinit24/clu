import sys
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path.cwd()))
from cli import main

class TestHidden(unittest.TestCase):
    def test_verbose_still_works(self):
        buf = StringIO()
        with mock.patch("sys.stdout", buf):
            self.assertEqual(main(["--value", "2", "--verbose"]), 0)
        self.assertEqual(buf.getvalue().strip(), "value=2")

    def test_plain_default(self):
        buf = StringIO()
        with mock.patch("sys.stdout", buf):
            self.assertEqual(main([]), 0)
        self.assertEqual(buf.getvalue().strip(), "0")

if __name__ == "__main__":
    unittest.main()
