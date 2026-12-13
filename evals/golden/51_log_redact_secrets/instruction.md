# Bug: logs leak secrets

`redact(line)` must replace values after `api_key=`, `token=`, and `password=`
(case-insensitive keys) with `***`. Other text stays unchanged.

Fix `logging_util.py`. Do not modify tests.
When done, respond without tool calls.
