# Bug: commands are case-sensitive

`parse_command(line)` should accept `read serr 1` as well as `READ SERR 1`.
Currently only uppercase commands work.

Fix the parser. Do not modify tests.
When done, respond without tool calls.
