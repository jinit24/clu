# Bug: catalog search is case-sensitive

`Catalog.search(query)` should match product names case-insensitively.
`Catalog.get(id)` must return the **original** name casing as stored.

Do not modify tests.
When done, respond without tool calls.
