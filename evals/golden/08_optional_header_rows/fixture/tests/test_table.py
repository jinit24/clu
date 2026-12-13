import unittest
from table import format_table

class TestTable(unittest.TestCase):
    def test_default(self):
        self.assertEqual(format_table(["a", "b"]), "a\nb")

if __name__ == "__main__":
    unittest.main()
