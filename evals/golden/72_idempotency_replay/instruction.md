# Bug: idempotency keys not replayed

`IdempotencyStore` maps key -> response. `begin(key)` returns existing response
if present, else None. `complete(key, response)` stores it. Concurrent begin for
new keys is fine sequentially here.

Fix `idem.py`. Do not modify tests.
When done, respond without tool calls.
