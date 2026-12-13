import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from app.cli import build_parser, main
from app.client import InventoryClient


class CaptureTransport:
    def __init__(self):
        self.request = None

    def get(self, path, params):
        self.request = (path, params)
        return params


class FlowTests(unittest.TestCase):
    def test_cli_setting_reaches_real_client_request(self):
        transport = CaptureTransport()
        result = main(["inventory", "--page-size", "9", "--page", "3"], transport)
        self.assertEqual(result, {"page": 3, "per_page": 9})
        self.assertEqual(transport.request, ("/inventory", {"page": 3, "per_page": 9}))

    def test_default_and_existing_python_callers_are_compatible(self):
        transport = CaptureTransport()
        InventoryClient(transport).list_inventory()
        self.assertEqual(transport.request[1], {"page": 1, "per_page": 25})
        self.assertEqual(main(["inventory"], CaptureTransport()), {"page": 1, "per_page": 25})

    def test_documented_option_is_available(self):
        readme = Path("README.md").read_text()
        self.assertIn("--page-size", readme)
        self.assertIn("25", readme)

    def test_size_must_be_positive(self):
        for value in ("0", "-2"):
            with self.subTest(value=value):
                with self.assertRaises(SystemExit) as error:
                    build_parser().parse_args(["inventory", "--page-size", value])
                self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
