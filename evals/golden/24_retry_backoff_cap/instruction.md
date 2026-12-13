# Feature: exponential backoff with cap

`next_delay(attempt, base=0.5, factor=2.0, cap=8.0)` should return
`min(cap, base * factor ** attempt)` for attempt starting at 0.

Implement correctly. Do not modify tests.
When done, respond without tool calls.
