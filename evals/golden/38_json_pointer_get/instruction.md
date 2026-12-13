# Bug: JSON Pointer getter

`get_pointer(doc, pointer)` implements a subset of RFC 6901 (`""` root, `/a~1b` escapes).
`~0` -> `~`, `~1` -> `/`. Current code splits naively.

Fix it. Do not modify tests.
When done, respond without tool calls.
