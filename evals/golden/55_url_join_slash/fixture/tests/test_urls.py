import unittest
from urls import url_join

class TestUrls(unittest.TestCase):
    def test_join(self):
        self.assertEqual(url_join("https://a.com/", "/v1"), "https://a.com/v1")
        self.assertEqual(url_join("https://a.com", "v1"), "https://a.com/v1")
        self.assertEqual(url_join("https://a.com/", "v1/"), "https://a.com/v1/")

if __name__ == "__main__":
    unittest.main()
