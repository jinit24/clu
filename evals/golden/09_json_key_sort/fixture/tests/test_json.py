import unittest
from stable_json import dumps

class TestJson(unittest.TestCase):
    def test_sorted(self):
        self.assertEqual(dumps({"b": 1, "a": 2}), '{"a": 2, "b": 1}')

if __name__ == "__main__":
    unittest.main()
