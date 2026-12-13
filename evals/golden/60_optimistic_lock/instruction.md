# Bug: optimistic lock ignores version

`update(row, expected_version, **fields)` must raise `Conflict` if
`row["version"] != expected_version`, else apply fields and increment version.

Fix `locking.py`. Do not modify tests.
When done, respond without tool calls.
