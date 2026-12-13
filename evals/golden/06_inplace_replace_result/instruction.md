# Bug: string replace result discarded

`normalize_exponent(text)` should replace `E` with `D` in the returned string.
The current code calls replace but ignores the return value.

Fix it. Do not modify tests.
When done, respond without tool calls.
