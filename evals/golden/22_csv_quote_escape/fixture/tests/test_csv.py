import unittest
from csvutil import to_csv_row

class TestCsv(unittest.TestCase):
    def test_comma(self):
        self.assertEqual(to_csv_row(["a", "b,c", "d"]), 'a,"b,c",d')

    def test_quote(self):
        self.assertEqual(to_csv_row(['say "hi"']), '"say ""hi"""')

if __name__ == "__main__":
    unittest.main()
