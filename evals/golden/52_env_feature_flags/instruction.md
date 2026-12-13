# Bug: feature flags mis-parse env

`flags_from_env(environ)` reads `FF_<NAME>` values.
Truthy: 1/true/yes/on (any case). Falsy: 0/false/no/off/empty.
Unknown values raise ValueError. Missing keys default to False.

Fix `flags.py`. Do not modify tests.
When done, respond without tool calls.
