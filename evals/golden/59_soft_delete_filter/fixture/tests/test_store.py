import unittest
from store import Store

class TestStore(unittest.TestCase):
    def test_soft(self):
        s = Store()
        s.add(1, "a")
        s.add(2, "b")
        s.delete(1)
        active = s.list_active()
        self.assertEqual([r["id"] for r in active], [2])
        self.assertIsNotNone(s.rows[1]["deleted_at"])

if __name__ == "__main__":
    unittest.main()
