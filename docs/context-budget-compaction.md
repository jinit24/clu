# Context budgets and compaction

Clu estimates history size from its JSON representation (roughly four
characters per token). Before a model request, old outputs from safe read-only
shell tools are replaced with a short marker, keeping the five newest such
outputs. Near the configured input limit, Clu asks the model for a concise
handoff and sends that with the remaining system and user messages.

Compaction affects only the request copy; the session transcript on disk is
preserved. The estimate is approximate, so an unusually large tool schema or
provider-specific overhead can still cause a request to exceed the real limit.

For session persistence and an optional forced compaction dry run, see
[session recovery](session-recovery.md).
