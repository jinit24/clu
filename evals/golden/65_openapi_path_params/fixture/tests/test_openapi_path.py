import unittest
from openapi_path import match_path

class TestPath(unittest.TestCase):
    def test_match(self):
        self.assertEqual(
            match_path("/users/{id}/books/{book}", "/users/7/books/abc"),
            {"id": "7", "book": "abc"},
        )

    def test_miss(self):
        self.assertIsNone(match_path("/users/{id}", "/users/7/extra"))

if __name__ == "__main__":
    unittest.main()
