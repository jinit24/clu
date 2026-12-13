import unittest
from locking import update, Conflict

class TestLock(unittest.TestCase):
    def test_ok(self):
        row = {"version": 1, "name": "a"}
        out = update(row, 1, name="b")
        self.assertEqual(out["name"], "b")
        self.assertEqual(out["version"], 2)

    def test_conflict(self):
        row = {"version": 3, "name": "a"}
        with self.assertRaises(Conflict):
            update(row, 2, name="b")

if __name__ == "__main__":
    unittest.main()
