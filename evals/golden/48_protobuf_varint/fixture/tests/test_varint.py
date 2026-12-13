import unittest
from varint import encode_varint, decode_varint

class TestVarint(unittest.TestCase):
    def test_roundtrip(self):
        for n in [0, 1, 127, 128, 300, 2**31 - 1]:
            buf = encode_varint(n)
            val, off = decode_varint(buf, 0)
            self.assertEqual(val, n)
            self.assertEqual(off, len(buf))

if __name__ == "__main__":
    unittest.main()
