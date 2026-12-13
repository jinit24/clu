# Bug: metric names not sanitized

`metric_name(raw)` must match `^[a-zA-Z_:][a-zA-Z0-9_:]*$`.
Replace invalid chars with `_`; if the first char is invalid, prefix `m_`.

Fix `metrics.py`. Do not modify tests.
When done, respond without tool calls.
