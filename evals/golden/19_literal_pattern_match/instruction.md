# Bug: find_version uses regex metacharacters wrong

`find_version(text)` should find a literal `v1.2.3`-style tag using a correct pattern.
It currently uses an unescaped dot-insensitive bug that also matches `v1X2Y3`.

Require dots to be literal. Do not modify tests.
When done, respond without tool calls.
