# Bug: sliding window rate limiter

`RateLimiter(limit, window)` allows at most `limit` calls in any sliding
`window` seconds (using a provided `now` callable for tests).
`allow(now=...)` returns True/False.

Fix the broken window logic. Do not modify tests.
When done, respond without tool calls.
