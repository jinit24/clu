A deployment needs the inventory CLI's page-size setting to work end to end.

Support `--page-size N` on the `inventory` command. It must affect the page
size used by the actual API client request, not merely parse successfully.
When omitted, keep the current default. Reject zero and negative values with a
clear CLI error. Keep the public function usable by existing callers, update
the relevant usage documentation, and do not edit tests.

Trace the CLI/configuration/client path and implement this as one coherent
change. Run the available tests and report verification.
