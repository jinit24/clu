# Bug: Accept header negotiation incomplete

`negotiate(accept_header, available)` should pick the best type from `available`
using simple q-values (`type/subtype;q=0.8`). Default q=1. Prefer higher q, then
list order in `available`.

Return None if nothing matches. Do not modify tests.
When done, respond without tool calls.
