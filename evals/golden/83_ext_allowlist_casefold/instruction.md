# Bug: upload extension check is case-sensitive

`allowed(filename, exts)` should return True when the file extension matches
one of `exts` **case-insensitively** (use casefold semantics). `exts` entries
are lowercase like `.png`.

Empty filename or missing extension -> False.
Do not modify tests.
When done, respond without tool calls.
