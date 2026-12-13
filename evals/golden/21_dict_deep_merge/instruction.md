# Bug: deep merge overwrites nested dicts

`deep_merge(a, b)` should recursively merge dict values. Nested dicts are currently
replaced wholesale by `b`.

Fix it. Do not modify tests.
When done, respond without tool calls.
