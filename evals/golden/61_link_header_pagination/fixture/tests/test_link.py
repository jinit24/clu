import unittest
from linkhdr import parse_link_header

class TestLink(unittest.TestCase):
    def test_parse(self):
        h = '<https://api.example/p=2>; rel="next", <https://api.example/p=5>; rel="last"'
        self.assertEqual(
            parse_link_header(h),
            {"next": "https://api.example/p=2", "last": "https://api.example/p=5"},
        )

if __name__ == "__main__":
    unittest.main()
