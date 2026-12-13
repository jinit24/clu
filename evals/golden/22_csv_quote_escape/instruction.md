# Bug: CSV fields with commas break rows

`to_csv_row(fields)` must quote fields that contain commas and escape internal quotes
by doubling them (RFC-style).

Fix it. Do not modify tests.
When done, respond without tool calls.
