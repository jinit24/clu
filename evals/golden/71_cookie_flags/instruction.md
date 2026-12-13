# Bug: session cookie missing flags

`build_set_cookie(name, value, *, secure=True)` must produce a Set-Cookie string
including `HttpOnly`, `SameSite=Lax`, and `Secure` when secure=True.

Fix `cookies.py`. Do not modify tests.
When done, respond without tool calls.
