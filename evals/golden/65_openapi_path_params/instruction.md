# Bug: path param extraction

`match_path(template, path)` where template has `{id}` segments.
Return dict of params or None if no match. Templates are `/`-separated.

Fix `openapi_path.py`. Do not modify tests.
When done, respond without tool calls.
