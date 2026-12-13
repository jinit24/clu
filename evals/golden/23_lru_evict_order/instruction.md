# Bug: LRU cache evicts wrong key

`LRU.get/set` with capacity N should evict the least-recently-used key on overflow.
Gets must count as use. Current code evicts insertion-oldest ignoring gets.

Fix it. Do not modify tests.
When done, respond without tool calls.
