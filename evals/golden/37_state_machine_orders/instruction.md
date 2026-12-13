# Bug: order state machine allows illegal transitions

Valid transitions: `new -> paid -> shipped -> done`, and `new -> canceled`.
`Order.transition(to)` must raise ValueError on illegal moves; update `.status` otherwise.

Fix it. Do not modify tests.
When done, respond without tool calls.
