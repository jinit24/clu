import unittest
from merge import deep_merge

class TestMerge(unittest.TestCase):
    def test_nested(self):
        self.assertEqual(
            deep_merge({"x": {"a": 1}}, {"x": {"b": 2}}),
            {"x": {"a": 1, "b": 2}},
        )

if __name__ == "__main__":
    unittest.main()
