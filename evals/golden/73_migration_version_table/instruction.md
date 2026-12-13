# Bug: migrations re-apply

`Migrator.apply(name, fn)` runs `fn(conn)` only if `name` not in table
`schema_migrations(name TEXT PRIMARY KEY)`. Create the table if needed.

Fix `migrate.py`. Do not modify tests.
When done, respond without tool calls.
