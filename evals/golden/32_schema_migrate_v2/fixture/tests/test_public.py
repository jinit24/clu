import unittest
from storage import load, save

class TestPublic(unittest.TestCase):
    def test_v2_roundtrip(self):
        data = {"user": {"name": "a"}}
        self.assertEqual(load(save(data)), data)

if __name__ == "__main__":
    unittest.main()
