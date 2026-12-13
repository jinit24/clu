# Bug: filter pushdown past projection

`plan(ops)` gets a list of ops: `{"op":"scan","table":...}`, `{"op":"project","cols":[...]}`,
`{"op":"filter","pred":...}`. If a filter only references projected columns, it may
sit above project; push it below project when possible (filter before project)
to match the expected plan shape in tests.

Fix `planner.py`. Do not modify tests.
When done, respond without tool calls.
