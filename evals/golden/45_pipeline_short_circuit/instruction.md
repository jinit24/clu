# Bug: pipeline should stop on Failure

`Pipeline` runs stages; if a stage returns an object with `.ok is False`, stop and
return that failure. Otherwise pass `.value` to the next stage (or the raw value
if it has no `.ok`).

Fix `pipeline.py`. Do not modify tests.
When done, respond without tool calls.
