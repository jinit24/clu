# Bug: parse_int rejects underscores

`numbers.parse_int(text)` should accept underscores as digit separators
(`"1_000"` -> 1000). Keep the package export surface working:
`from numbers_kit import parse_int` and legacy alias `from numbers_kit import to_int`
must both work.

Do not modify tests.
When done, respond without tool calls.
