# Bug: CLI missing --format=json

`cli.main(argv)` must support `--format json` and print a JSON object
`{"ok": true, "value": <int>}` for `cli.main(["--value", "3", "--format", "json"])`.

Existing flags must keep working: `--value N` (default 0) and `--verbose`
(prints `value=<n>` to stdout). Do not modify tests.
When done, respond without tool calls.
