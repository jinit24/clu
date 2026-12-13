# Bug: CI cache key unstable

`cache_key(os_name, requirements_text)` returns
`{os_name}-pip-{sha256_12}` where sha256_12 is the first 12 hex chars of the
SHA-256 of requirements_text (utf-8).

Fix `ci_cache.py`. Do not modify tests.
When done, respond without tool calls.
