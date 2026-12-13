# Feature: event bus wildcards

`Bus.subscribe(topic, fn)` / `Bus.publish(topic, payload)`.
Topics like `user.*` should match `user.created`. Exact topics match exactly.
`*` matches a single dotted segment only.

Fix `bus.py`. Do not modify tests.
When done, respond without tool calls.
