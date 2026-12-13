import unittest
from flags import flags_from_env

class TestFlags(unittest.TestCase):
    def test_truthy(self):
        self.assertEqual(flags_from_env({"FF_BETA": "YES"}), {"beta": True})

    def test_falsy(self):
        self.assertEqual(flags_from_env({"FF_BETA": "0"}), {"beta": False})

    def test_bad(self):
        with self.assertRaises(ValueError):
            flags_from_env({"FF_BETA": "maybe"})

if __name__ == "__main__":
    unittest.main()
