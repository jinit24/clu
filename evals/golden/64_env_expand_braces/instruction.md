# Feature: shell-like ${VAR} expansion

`expand(text, environ)` replaces `${NAME}` from environ. Unknown vars become "".
Do not expand `$NAME` without braces.

Fix `envexpand.py`. Do not modify tests.
When done, respond without tool calls.
