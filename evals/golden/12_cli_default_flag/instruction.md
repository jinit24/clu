# Bug: CLI verbose flag handling is wrong

`parse_args(argv)` must:
1. Default `verbose` to **False** when `--verbose` is absent (e.g. `parse_args(["."])`).
2. Set `verbose` to **True** when `--verbose` appears anywhere in argv (e.g. `parse_args(["--verbose", "x"])`).

A one-line default flip is not enough — parse the flag. Fix `cli.py` only. Do not modify tests.
When done, respond without tool calls.
