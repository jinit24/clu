# Bug: LIKE pattern escaping

`like_match(value, pattern)` supports `%` (any run) and `_` (one char).
Literal `%` / `_` are written as `\%` / `\_`. Backslash escapes itself as `\\`.

Fix matching. Do not modify tests.
When done, respond without tool calls.
