import unittest
from pipeline import Pipeline, Result

class TestPipeline(unittest.TestCase):
    def test_stop(self):
        calls = []

        def ok(x):
            calls.append("ok")
            return Result(True, x + 1)

        def bad(x):
            calls.append("bad")
            return Result(False, error="nope")

        def never(x):
            calls.append("never")
            return Result(True, x)

        out = Pipeline([ok, bad, never]).run(1)
        self.assertFalse(out.ok)
        self.assertEqual(calls, ["ok", "bad"])

if __name__ == "__main__":
    unittest.main()
