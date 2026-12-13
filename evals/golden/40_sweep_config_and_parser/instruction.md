# SWE-sweep: config + parser bugs

Explore every module and fix incorrect behavior. Do not edit `tests/`.
Keep public tests passing. Known product requirements (locations not given):
- `load_config` coerces true/false/yes/no (any case) to bools; leave other values as strings
- `parse_ints` rejects empty tokens with ValueError
When done, respond without tool calls.
