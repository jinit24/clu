# Bug: empty inputs crash

`transform(xs, ys)` should return empty lists when given empty inputs, preserving length 0.
It currently raises.

Fix it. Do not modify tests.
When done, respond without tool calls.
