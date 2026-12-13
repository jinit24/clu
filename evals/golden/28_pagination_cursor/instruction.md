# Bug: page cursor skips items

`paginate(items, cursor, limit)` returns `{"items": ..., "next_cursor": ...}`.
`cursor` is the start index; `next_cursor` is None on the last page.
Current code uses exclusive end as the next cursor incorrectly and drops items.

Fix it. Do not modify tests.
When done, respond without tool calls.
