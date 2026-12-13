# Bug: plugins run in wrong order

`Registry` should run hooks by ascending priority (stable for ties).
Currently sorts descending.

Fix `plugins.py`. Do not modify tests.
When done, respond without tool calls.
