# Bug: retry helper double-invokes on success

`call_with_retry(fn, retries=2)` should call `fn` once when it succeeds.
On exception, retry up to `retries` additional times. It currently mis-counts
and can invoke `fn` more than once even when the first call succeeds.

Do not modify tests.
When done, respond without tool calls.
