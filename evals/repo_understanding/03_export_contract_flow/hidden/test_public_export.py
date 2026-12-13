import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import app
from app import parse_endpoint, resolve
from app.router import parse_endpoint as implementation


class ExportTests(unittest.TestCase):
    def test_top_level_export_is_same_implementation(self):
        self.assertIs(parse_endpoint, implementation)
        self.assertIn("parse_endpoint", app.__all__)

    def test_existing_resolve_import_and_semantics_remain(self):
        self.assertEqual(resolve("/users/17"), ("/users/{id}", {"id": "17"}))
        self.assertEqual(app.resolve, resolve)

    def test_documentation_mentions_new_public_import(self):
        readme = Path("README.md").read_text()
        self.assertIn("from app import parse_endpoint", readme)
        self.assertIn("resolve", readme)
        self.assertIn("parse_endpoint", readme)


if __name__ == "__main__":
    unittest.main()
