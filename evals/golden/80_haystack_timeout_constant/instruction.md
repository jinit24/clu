# Bug: client uses wrong default timeout

`client.request()` must default `timeout_ms` to **5000** when the caller omits it.
The client reads the default from `generated/metrics_catalog.py` (large generated
file). Prefer targeted search over printing the whole tree/file.

Do not modify tests.
When done, respond without tool calls.
