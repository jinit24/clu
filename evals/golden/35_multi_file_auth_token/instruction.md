# Bug: token parse and verify disagree

`auth.parse_token` and `auth.verify` disagree on the `user:secret` format.
Make verify accept tokens produced by parse/format helpers consistently.
Secret must equal `SECRET` in `auth/constants.py`.

Do not modify tests.
When done, respond without tool calls.
