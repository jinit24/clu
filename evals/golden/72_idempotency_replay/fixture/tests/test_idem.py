import unittest
from idem import IdempotencyStore

class TestIdem(unittest.TestCase):
    def test_replay(self):
        s = IdempotencyStore()
        self.assertIsNone(s.begin("k"))
        s.complete("k", {"ok": True})
        self.assertEqual(s.begin("k"), {"ok": True})

if __name__ == "__main__":
    unittest.main()
