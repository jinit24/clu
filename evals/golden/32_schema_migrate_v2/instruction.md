# Incomplete migration

`storage.load(raw)` must accept both v1 `{"name": ...}` and v2
`{"user": {"name": ...}}`, always returning v2 shape.
`storage.save(obj)` must write v2.

Fix `storage.py` (and helpers if needed). Do not modify tests.
When done, respond without tool calls.
