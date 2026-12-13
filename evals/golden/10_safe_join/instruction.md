# Bug: path join allows escaping root

`safe_join(root, user_path)` must resolve under `root` and reject `..` escapes with ValueError.
Currently it naively joins.

Fix it. Do not modify tests.
When done, respond without tool calls.
