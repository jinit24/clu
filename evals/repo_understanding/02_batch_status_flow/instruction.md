Add a supported `--dry-run` mode to the batch job CLI.

Dry-run must calculate the per-job plan (`would-run:<job>`) without dispatching
jobs or mutating the queue. Keep current behavior unchanged when the flag is
absent. Update the documented command
usage and do not edit tests.

Trace the CLI, batch processor, queue, and dispatcher paths before changing
code. Run the available tests and report how you verified dispatch and queue
state are untouched in dry-run mode.
