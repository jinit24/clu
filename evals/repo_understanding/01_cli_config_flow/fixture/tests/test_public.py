import unittest
from app.cli import build_parser
from app.config import page_size


class PublicTests(unittest.TestCase):
    def test_default_size_documented_by_config(self):
        self.assertEqual(page_size(), 25)

    def test_existing_page_option_remains(self):
        args = build_parser().parse_args(["inventory", "--page", "3"])
        self.assertEqual(args.page, 3)


if __name__ == "__main__":
    unittest.main()
