# Bug: email validation too weak

`is_valid_email(addr)` requires exactly one `@`, non-empty local and domain,
domain contains a dot, no spaces. Local/domain charset: alnum plus `. _ + -`.

Fix `emailok.py`. Do not modify tests.
When done, respond without tool calls.
