# Bug: middleware runs in reverse order

`apply_middleware(handler, middleware)` should wrap so middleware runs in
**list order** on the way in: first middleware sees the request first.
Today the stack is reversed.

Each middleware is `mw(next_handler) -> handler` with
`handler(req) -> resp`.

Do not modify tests.
When done, respond without tool calls.
