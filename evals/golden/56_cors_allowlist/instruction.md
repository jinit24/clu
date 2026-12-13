# Bug: CORS origin allowlist too loose

`cors_origin(request_origin, allowed)` returns `request_origin` if it is in
`allowed` (exact match), else None. Do not substring-match.

Fix `cors.py`. Do not modify tests.
When done, respond without tool calls.
