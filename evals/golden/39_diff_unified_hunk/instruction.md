# Feature: minimal unified hunk header

`hunk_header(old_start, old_count, new_start, new_count)` returns
`@@ -old_start,old_count +new_start,new_count @@` with the usual omission of
`,1` when count is 1 (e.g. `@@ -3 +5,2 @@` if old_count=1 and new_count=2).

Fix the formatter. Do not modify tests.
When done, respond without tool calls.
