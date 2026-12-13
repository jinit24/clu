# Bug: Retry-After parsing

`retry_after_seconds(header, now_epoch)` accepts either an integer delay
(`"120"`) or an HTTP-date. Return seconds to wait (>=0). Invalid -> ValueError.

For date form, use `email.utils.parsedate_to_datetime`.

Fix `http_retry.py`. Do not modify tests.
When done, respond without tool calls.
