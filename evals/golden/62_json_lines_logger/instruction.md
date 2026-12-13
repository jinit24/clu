# Bug: JSONL logger writes invalid lines

`log_event(stream, event: dict)` must write one JSON object per line (compact),
UTF-8, ending with `\n`, keys sorted for stability.

Fix `jsonl_log.py`. Do not modify tests.
When done, respond without tool calls.
