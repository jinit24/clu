# Bug: dumps is not stable

`dumps(data)` must return JSON with sorted keys for stable diffs.
It currently preserves insertion order without sorting.

Fix it. Do not modify tests.
When done, respond without tool calls.
