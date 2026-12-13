Interactive sessions must be resumable without corrupting the model's tool-call protocol.

Trace session persistence, transcript reconstruction, and the interactive agent's
message loop. Implement resume so valid messages remain in order and assistant tool
calls remain paired with their exact tool results by call ID. If the transcript ends
with a tool call whose result is missing, resume must not re-execute that call: report
a clear recoverable error and leave the history unchanged. A malformed final JSONL
record may be discarded while preserving all preceding valid records. A malformed
record in the middle must not silently reorder or discard the valid tail.

Keep existing text-only resume behavior compatible. Do not modify tests. Use the
fake model/tool tests to verify continuation, repeated resume, and recovery behavior.
