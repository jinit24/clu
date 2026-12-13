# Bug: webhook HMAC verification wrong

`verify_signature(secret, body: bytes, header)` checks GitHub-style
`sha256=<hex>` HMAC-SHA256 of body with secret. Use `hmac.compare_digest`.

Fix `webhooks.py`. Do not modify tests.
When done, respond without tool calls.
