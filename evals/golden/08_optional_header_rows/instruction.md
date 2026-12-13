# Feature: support header_rows

`format_table(rows, header_rows=None)` currently ignores metadata.
When `header_rows` is provided (e.g. `["name", "unit"]`), prepend those rows before the data.
Default behavior with `header_rows=None` must stay: just join data rows with newlines.

Do not modify tests.
When done, respond without tool calls.
