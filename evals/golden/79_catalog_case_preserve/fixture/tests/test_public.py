import unittest
from catalog import Catalog

class TestPublic(unittest.TestCase):
    def test_search(self):
        c = Catalog([{"id": "1", "name": "iPhone"}, {"id": "2", "name": "Pixel"}])
        self.assertEqual(c.search("iphone"), ["1"])

if __name__ == "__main__":
    unittest.main()
