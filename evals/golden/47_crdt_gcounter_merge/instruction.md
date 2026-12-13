# Bug: G-Counter merge

`GCounter` is a grow-only counter keyed by replica id.
`inc(replica)`, `value()`, and `merge(other)` must take per-replica maxima.

Fix `crdt.py`. Do not modify tests.
When done, respond without tool calls.
