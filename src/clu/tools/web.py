from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import socket
import urllib.parse
import urllib.request
from html.parser import HTMLParser


class WebSearchTool:
    """Search with a configured SearXNG JSON endpoint (CLU_SEARXNG_URL)."""

    name = "web_search"

    def __init__(self, *, timeout: int = 12, max_results: int = 5, max_chars: int = 6_000, endpoint: str | None = None):
        self.timeout = timeout
        self.max_results = max_results
        self.max_chars = max_chars
        self.endpoint = endpoint.rstrip("/") if endpoint else None

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": "Search public web pages using a SearXNG JSON endpoint. Returns ranked candidate titles, URLs, and snippets, not verified evidence. Fetch sources before relying on claims; cite URLs. Search errors are distinct from empty results.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 8},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        }

    def call(self, args: dict) -> dict:
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            return {"status": "error", "error": "query must be a non-empty string"}
        count = args.get("max_results", self.max_results)
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 8:
            return {"status": "error", "error": "max_results must be an integer from 1 to 8"}
        configured_endpoint = self.endpoint or os.environ.get("CLU_SEARXNG_URL")
        # Public instances are best-effort services: one can be rate-limited or
        # temporarily unavailable. Keep explicit configuration deterministic;
        # only rotate through known public instances for the built-in default.
        endpoints = ([configured_endpoint.rstrip("/")] if configured_endpoint else [
            "https://baresearch.org",
            "https://anonsearch.win",
            "https://searx.tiekoetter.com",
        ])
        errors = []
        for endpoint in endpoints:
            try:
                parsed = urllib.parse.urlparse(endpoint)
                if parsed.scheme != "https" or not parsed.hostname:
                    raise ValueError("SearXNG endpoint must be an absolute HTTPS URL")
                _validate_public_url(endpoint)
                search_url = endpoint + "/search?" + urllib.parse.urlencode({"q": query.strip(), "format": "json", "language": "en"})
                page = _get(search_url, self.timeout, 2_000_000, accept="application/json")
                try:
                    payload = json.loads(page.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError("SearXNG returned malformed JSON; the instance may block JSON format") from exc
                if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                    raise ValueError("SearXNG response is missing a results array")
                results = []
                for item in payload["results"]:
                    if not isinstance(item, dict):
                        continue
                    title, url = item.get("title"), item.get("url")
                    if not isinstance(title, str) or not isinstance(url, str):
                        continue
                    if not title.strip() or not url.startswith(("http://", "https://")):
                        continue
                    snippet = item.get("content", "")
                    results.append({
                        "title": html.unescape(title).strip()[:300],
                        "url": url,
                        "snippet": html.unescape(snippet).strip()[:self.max_chars] if isinstance(snippet, str) else "",
                        "source": item.get("engine") if isinstance(item.get("engine"), str) else None,
                    })
                    if len(results) >= count:
                        break
                if not results:
                    return {"status": "no_results", "query": query, "results": []}
                return {"status": "ok", "query": query, "results": results}
            except Exception as error:
                errors.append(f"{endpoint}: {type(error).__name__}: {error}")
        return {"status": "error", "error": "SearXNG search failed: " + " | ".join(errors)}


class WebFetchTool:
    """Fetch public HTTP(S) pages and extract readable text, without executing scripts."""

    name = "web_fetch"

    def __init__(self, *, timeout: int = 12, max_bytes: int = 1_500_000, max_chars: int = 12_000):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_chars = max_chars

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": "Fetch a public web page URL and extract text for reading. Does not run JavaScript or interact with authenticated pages.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "HTTP or HTTPS URL"}},
                "required": ["url"],
                "additionalProperties": False,
            },
        }

    def call(self, args: dict) -> dict:
        url = args.get("url")
        if not isinstance(url, str):
            return {"status": "error", "error": "url must be a string"}
        try:
            final_url = _validate_public_url(url)
            body = _get(final_url, self.timeout, self.max_bytes, accept="text/html,text/plain,application/xhtml+xml")
            text = body.decode("utf-8", errors="replace")
            parser = _TextExtractor()
            parser.feed(text)
            content = re.sub(r"\n{3,}", "\n\n", parser.text())
            truncated = len(content) > self.max_chars
            return {
                "status": "ok",
                "url": final_url,
                "title": parser.title[:300],
                "text": content[:self.max_chars],
                "truncated": truncated,
            }
        except Exception as error:
            return {"status": "error", "error": f"web fetch failed: {type(error).__name__}: {error}"}


class _TextExtractor(HTMLParser):
    HIDDEN = {"script", "style", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.in_title = False
        self.hidden_depth = 0

    @property
    def title(self) -> str:
        return " ".join(" ".join(self.title_parts).split())

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden_depth += 1
        if tag == "title":
            self.in_title = True
        if tag in {"p", "div", "li", "h1", "h2", "h3", "br", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN and self.hidden_depth:
            self.hidden_depth -= 1
        if tag == "title":
            self.in_title = False
        if tag in {"p", "div", "li", "h1", "h2", "h3", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if not self.hidden_depth:
            self.parts.append(data)

    def text(self) -> str:
        output = []
        for line in "".join(self.parts).splitlines():
            line = " ".join(html.unescape(line).split())
            if line and (not output or output[-1] != line):
                output.append(line)
        return "\n".join(output).strip()


def _validate_public_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("only absolute HTTP and HTTPS URLs are supported")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are not allowed")
    if parsed.port not in (None, 80, 443):
        raise ValueError("non-standard URL ports are not allowed")
    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as error:
        raise ValueError(f"hostname did not resolve: {error}") from error
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("private, loopback, and reserved network addresses are blocked")
    return urllib.parse.urlunparse(parsed)


class _PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        _validate_public_url(new_url)
        return super().redirect_request(request, fp, code, message, headers, new_url)


def _get(url: str, timeout: int, max_bytes: int, *, accept: str = "text/html,*/*;q=0.8") -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "CluCodingAgent/1.0", "Accept": accept},
    )
    opener = urllib.request.build_opener(_PublicRedirectHandler())
    with opener.open(request, timeout=timeout) as response:
        final_url = response.geturl()
        _validate_public_url(final_url)
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "text/plain", "application/xhtml+xml", "application/json"}:
            raise ValueError(f"unsupported content type: {content_type}")
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise ValueError(f"response exceeds {max_bytes} bytes")
        return body
