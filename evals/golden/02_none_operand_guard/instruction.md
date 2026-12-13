# Bug: mask merge crashes when operand has no mask

`merge_mask(left, right)` should treat a missing `right` mask like an empty mask.
Today it raises when `right.mask` is missing/`None`.

Fix without changing the public tests' files. Do not modify tests.
When done, respond without tool calls.
