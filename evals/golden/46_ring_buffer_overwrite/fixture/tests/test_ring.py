import unittest
from ring import RingBuffer

class TestRing(unittest.TestCase):
    def test_overwrite(self):
        r = RingBuffer(2)
        r.push(1); r.push(2); r.push(3)
        self.assertEqual(len(r), 2)
        self.assertEqual(r.pop(), 2)
        self.assertEqual(r.pop(), 3)

    def test_empty(self):
        r = RingBuffer(1)
        with self.assertRaises(IndexError):
            r.pop()

if __name__ == "__main__":
    unittest.main()
