# Bug: unique() loses order

`unique(items)` should dedupe while preserving first-seen order.
It currently returns a set-like unordered result via `list(set(...))`.

Fix it. Do not modify tests.
When done, respond without tool calls.
