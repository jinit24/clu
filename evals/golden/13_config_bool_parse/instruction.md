# Bug: config treats any non-empty string as True

`parse_bool(value)` must accept true/yes/1 and false/no/0 case-insensitively.
Other values raise ValueError.

Fix it. Do not modify tests.
When done, respond without tool calls.
