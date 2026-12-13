def encode_varint(n):
    return bytes([n & 0xFF])

def decode_varint(buf, offset=0):
    return buf[offset], offset + 1
