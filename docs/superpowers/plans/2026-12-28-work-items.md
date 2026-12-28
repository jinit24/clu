# Work Items Implementation Plan

> **For agentic workers:** Use test-driven development and verify the full suite.

**Goal:** Track and accept meaningful work uniformly whether the lead, a subagent, or a tool performs it.

**Architecture:** An opt-in, in-memory ledger owns work-item transitions. It uses the existing registry and subagent tool for execution. The one-shot runner blocks normal completion until required work is accepted and returns unresolved state on exit.

**Tech Stack:** Python 3.11+, unittest, existing Clu tools.

**Spec:** A work item has an objective, scope, inputs, deliverable, acceptance criterion, and executor. Returning evidence and accepting it are distinct. Preserve the existing roadway skill and subagent interface.

- [x] Write failing tests for incomplete required work, lead acceptance, failed checks, and worker return versus acceptance.
- [x] Add the work-item tool and register it only in opt-in one-shot runs.
- [x] Add a completion gate and expose the ledger in one-shot results and SWE-sweep metadata.
- [x] Document the built-in tool and CLI usage.
- [x] Verify the targeted tests, full unit suite, and CLI smoke test.

Review focus: worker errors or timeouts, failed tool checks, nonexistent item IDs, duplicate starts, and early model completion. No persistent queue or workspace isolation is introduced here.
