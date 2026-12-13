# Bug: unsigned varint encode/decode

Implement `encode_varint(n)` / `decode_varint(buf, offset=0)` for unsigned
protobuf-style base-128 varints. `decode` returns `(value, new_offset)`.

Fix `varint.py`. Do not modify tests.
When done, respond without tool calls.
