# Bug: topological sort ignores cycles

`topo_sort(graph)` where graph maps node -> list of dependencies.
Return a valid order (deps before node) or raise ValueError on a cycle.

Fix it. Do not modify tests.
When done, respond without tool calls.
