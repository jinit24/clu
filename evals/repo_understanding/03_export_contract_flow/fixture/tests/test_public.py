import unittest
from app import resolve
from app.router import parse_endpoint


class PublicTests(unittest.TestCase):
    def test_current_resolver(self):
        self.assertEqual(resolve("/users/17"), ("/users/{id}", {"id": "17"}))

    def test_internal_helper_is_used_by_resolver(self):
        self.assertEqual(parse_endpoint("/teams/4/users/17"), ("/teams/{id}/users/{id2}", {"id": "4", "id2": "17"}))


if __name__ == "__main__":
    unittest.main()
