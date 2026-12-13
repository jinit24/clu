# Bug: ring buffer size and overwrite

`RingBuffer(capacity)` supports `push`/`pop`/`__len__`.
When full, `push` overwrites the oldest element (and advances the read index).
`pop` from empty raises IndexError.

Fix `ring.py`. Do not modify tests.
When done, respond without tool calls.
