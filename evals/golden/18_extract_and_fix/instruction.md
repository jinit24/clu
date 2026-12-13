# Bug + cleanup

`report.py` has a duplicated average calculation and an off-by-one in the window.
1. Fix averages to use the full list (not `[:-1]`).
2. You may extract a helper if useful.

Do not modify tests.
When done, respond without tool calls.
