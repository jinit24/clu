# Bug: soft-deleted rows still listed

`Store.list_active()` should omit rows with `deleted_at` set.
`delete(id)` sets `deleted_at` to a timestamp string (any non-empty).

Fix `store.py`. Do not modify tests.
When done, respond without tool calls.
