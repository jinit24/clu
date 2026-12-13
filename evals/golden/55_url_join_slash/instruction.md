# Bug: URL join doubles or drops slashes

`url_join(base, path)` joins so exactly one slash separates base and path,
regardless of trailing/leading slashes. Preserve base scheme/host.

Fix `urls.py`. Do not modify tests.
When done, respond without tool calls.
