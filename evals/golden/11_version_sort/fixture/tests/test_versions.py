import unittest
from versions import sort_versions

class TestVersions(unittest.TestCase):
    def test_numeric(self):
        self.assertEqual(sort_versions(["1.10", "1.2", "1.9"]), ["1.2", "1.9", "1.10"])

if __name__ == "__main__":
    unittest.main()
