# Bug: compare datetimes across naive/aware

`is_after(a, b)` should raise TypeError if exactly one side is timezone-aware.
Naive-vs-naive and aware-vs-aware (same tz) compare by value.

Fix it. Do not modify tests.
When done, respond without tool calls.
