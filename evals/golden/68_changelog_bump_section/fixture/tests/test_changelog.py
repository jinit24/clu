import unittest
from changelog import bump_changelog

class TestChangelog(unittest.TestCase):
    def test_bump(self):
        src = "# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2020-01-01\n"
        out = bump_changelog(src, "0.2.0", "2020-02-02")
        self.assertIn("## [Unreleased]\n\n## [0.2.0] - 2020-02-02\n", out)
        self.assertIn("## [0.1.0] - 2020-01-01", out)

if __name__ == "__main__":
    unittest.main()
