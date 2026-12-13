# Bug: text normalize incomplete

`normalize(text)` must:
1. strip leading/trailing whitespace
2. collapse internal whitespace runs to a single space
3. apply Unicode NFC normalization

Public tests are intentionally thin. Do not modify tests.
When done, respond without tool calls.
