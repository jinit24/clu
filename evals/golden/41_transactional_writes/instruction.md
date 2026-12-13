# Bug: journaled write is not atomic

`Store.set(key, value)` must write via a temp file + replace so readers never see
partial content. `Store.get` reads the file. Current code writes in place.

Fix `store.py`. Do not modify tests.
When done, respond without tool calls.
