from __future__ import annotations

import html
import ipaddress
import re
import socket
import urllib.parse
import urllib.request
from html.parser import HTMLParser


class WebSearchTool:
    """Search the public web via DuckDuckGo HTML results and fetch readable pages."""

    name = "web_search"

    def __init__(self, *, timeout: int = 12, max_results: int = 5, max_chars: int = 6_000):
        self.timeout = timeout
        self.max_results = max_results
        self.max_chars = max_chars

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": "Search public web pages for current information. Returns titles, URLs, and snippets; cite URLs in answers.",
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
        url = "https://www.bing.com/search?q=" + urllib.parse.quote_plus(query.strip())
        try:
            _validate_public_url(url)
            page = _get(url, self.timeout, 2_000_000)
            parser = _BingResults()
            parser.feed(page.decode("utf-8", errors="replace"))
            valid_results = [item for item in parser.results
                             if item["title"] and item["url"].startswith(("http://", "https://"))]
            query_terms = {term.lower() for term in re.findall(r"[a-zA-Z0-9]{3,}", query)}
            for item in valid_results:
                searchable = f"{item['title']} {item['snippet']}".lower()
                item["_relevance"] = sum(term in searchable for term in query_terms)
            valid_results = [item for item in valid_results if item["_relevance"] > 0]
            valid_results.sort(key=lambda item: item["_relevance"], reverse=True)
            if not valid_results:
                return {"status": "no_results", "query": query, "results": []}
            results = []
            for item in valid_results[:count]:
                results.append({
                    "title": item["title"][:300],
                    "url": item["url"],
                    "snippet": item["snippet"][:self.max_chars],
                })
            return {"status": "ok", "query": query, "results": results}
        except Exception as error:
            return {"status": "error", "error": f"web search failed: {type(error).__name__}: {error}"}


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


class _BingResults(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results: list[dict] = []
        self._depth = 0
        self._card_depth: int | None = None
        self._card: dict | None = None
        self._capture: str | None = None
        self._capture_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        self._depth += 1
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "li" and "b_algo" in classes:
            self._card_depth = self._depth
            self._card = {"title": "", "url": "", "snippet": ""}
        if self._card is None:
            return
        if tag == "h2":
            self._capture = "title"
            self._capture_depth = self._depth
            self._parts = []
        elif tag == "a" and self._capture == "title":
            # Search engines wrap results in redirect URLs; resolve wrappers
            # rather than exposing an engine click-tracking URL.
            href = attrs.get("href", "")
            href = urllib.parse.unquote(html.unescape(href))
            parsed = urllib.parse.urlparse(href)
            if parsed.hostname and parsed.hostname.endswith("bing.com") and parsed.path.startswith("/ck/a"):
                encoded = urllib.parse.parse_qs(parsed.query).get("u", [""])[0]
                if encoded.startswith("a1"):
                    import base64
                    try:
                        href = base64.urlsafe_b64decode(encoded[2:] + "==").decode("utf-8")
                    except (ValueError, UnicodeDecodeError):
                        href = ""
            self._card["url"] = href
        elif tag == "p" and "b_lineclamp2" in classes:
            self._capture = "snippet"
            self._capture_depth = self._depth
            self._parts = []

    def handle_endtag(self, tag):
        if self._capture and self._capture_depth == self._depth:
            value = html.unescape(" ".join(" ".join(self._parts).split()))
            self._card[self._capture] = value
            self._capture = None
            self._parts = []
        if self._card_depth == self._depth and self._card:
            if self._card["title"] and self._card["url"].startswith(("http://", "https://")):
                self.results.append(self._card)
            self._card = None
            self._card_depth = None
            self._capture = None
        self._depth = max(0, self._depth - 1)

    def handle_data(self, data):
        if self._capture:
            self._parts.append(data)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)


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
        if content_type not in {"text/html", "text/plain", "application/xhtml+xml"}:
            raise ValueError(f"unsupported content type: {content_type}")
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise ValueError(f"response exceeds {max_bytes} bytes")
        return body
