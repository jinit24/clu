# Bug: foreign keys not enforced

`connect(path)` must return a sqlite3 connection with `PRAGMA foreign_keys=ON`
enabled (verify via pragma readback).

Fix `db.py`. Do not modify tests.
When done, respond without tool calls.
