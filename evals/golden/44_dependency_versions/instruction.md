# Bug: caret range matching

`satisfies(version, selector)` supports `^1.2.3` meaning >=1.2.3 <2.0.0
(SemVer major). Exact versions match equality. Versions are `major.minor.patch`.

Fix `semver.py`. Do not modify tests.
When done, respond without tool calls.
