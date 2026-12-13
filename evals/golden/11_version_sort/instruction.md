# Bug: versions sorted lexicographically

`sort_versions(versions)` should sort semver-like `major.minor` numerically
(`1.9` before `1.10`). It currently uses plain string sort.

Fix it. Do not modify tests.
When done, respond without tool calls.
