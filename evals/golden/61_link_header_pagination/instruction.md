# Feature: parse GitHub-style Link header

`parse_link_header(header)` returns dict like `{"next": url, "last": url}`
from `Link: <url>; rel="next", <url>; rel="last"`.

Fix `linkhdr.py`. Do not modify tests.
When done, respond without tool calls.
