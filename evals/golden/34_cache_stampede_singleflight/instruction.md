# Bug: singleflight does not coalesce

`SingleFlight.do(key, fn)` should ensure only one `fn` runs per key at a time;
concurrent waiters get the same result. The stub always calls `fn`.

Implement coalescing with a simple in-process lock map (threading is fine).
Do not modify tests.
When done, respond without tool calls.
