import unittest
from planner import plan

class TestPlanner(unittest.TestCase):
    def test_pushdown(self):
        ops = [
            {"op": "scan", "table": "t"},
            {"op": "project", "cols": ["a", "b"]},
            {"op": "filter", "pred": "a > 1"},
        ]
        out = plan(ops)
        self.assertEqual(
            out,
            [
                {"op": "scan", "table": "t"},
                {"op": "filter", "pred": "a > 1"},
                {"op": "project", "cols": ["a", "b"]},
            ],
        )

if __name__ == "__main__":
    unittest.main()
