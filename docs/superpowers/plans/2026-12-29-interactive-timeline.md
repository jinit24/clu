# Interactive timeline implementation plan

**Goal:** Give Clu responsive input, proportional effort, and a single readable record of what it is doing and what it completed.

**Architecture:** Separate local input commands, queued follow-ups, and cancellation. Scope effort and verification to the active request. Group runtime events into meaningful timeline steps; optional model-authored intent comes from the same request as the tools, while actual tool outcomes determine status.

**Tech stack:** Existing Python CLI, model adapter, JSONL sessions, and terminal renderer. Preserve one-shot plain JSON and ordinary terminal scrollback.

- [x] Steering: reproduce busy /status interrupting; separate inspection, queue and explicit redirection; handle input editing, Escape and terminal restoration. Test real in-flight operations and application of queued messages.
- [x] Pacing: reproduce an unnecessary Quick round and premature Deep finish; implement Auto/Quick/Normal/Deep with an override, task-local evidence, budget handoff and tests for each path.
- [x] Timeline: record intent, grouped actions and outcomes with bounded session history; use one active progress row and expandable details; verify mixed Markdown tables, real terminal widths and successful commands writing stderr.
- [x] Audit live and resumed flows with a deterministic provider, review the diff, and run the full suite (378 tests run, 3 skipped).
