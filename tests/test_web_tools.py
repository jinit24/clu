import json
import unittest
from email.message import Message
from unittest.mock import patch

from clu.tools.web import WebFetchTool, WebSearchTool, _TextExtractor, _validate_public_url


class Response:
    def __init__(self, body, content_type="application/json", url="https://search.example/search?q=x&format=json"):
        self.body = body
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        self.url = url

    def read(self, size=-1):
        return self.body[:size] if size > 0 else self.body

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class WebToolTests(unittest.TestCase):
    def setUp(self):
        self.tool = WebSearchTool(endpoint="https://search.example", max_results=3)

    def test_search_uses_searx_json_and_preserves_rank_order(self):
        payload = {"results": [
            {"title": "First &amp; best", "url": "https://ferc.gov/order", "content": "Official order", "engine": "engine-a"},
            {"title": "Second", "url": "https://example.org/second", "content": "Another result"},
        ]}
        with patch("clu.tools.web._validate_public_url", return_value="https://search.example"), patch("clu.tools.web._get", return_value=json.dumps(payload).encode()) as get:
            result = self.tool.call({"query": "FERC storage", "max_results": 2})
        self.assertEqual(result["status"], "ok")
        self.assertEqual([r["title"] for r in result["results"]], ["First & best", "Second"])
        self.assertEqual(result["results"][0]["source"], "engine-a")
        self.assertIn("format=json", get.call_args.args[0])
        self.assertIn("FERC+storage", get.call_args.args[0])
        self.assertEqual(get.call_args.kwargs["accept"], "application/json")

    def test_distinguishes_no_results_from_instance_failure(self):
        with patch("clu.tools.web._validate_public_url", return_value="https://search.example"), patch("clu.tools.web._get", return_value=b'{"results":[]}'):
            self.assertEqual(self.tool.call({"query": "none"})["status"], "no_results")
        with patch("clu.tools.web._validate_public_url", return_value="https://search.example"), patch("clu.tools.web._get", return_value=b"challenge page"):
            failed = self.tool.call({"query": "blocked"})
        self.assertEqual(failed["status"], "error")
        self.assertIn("malformed JSON", failed["error"])

    def test_builtin_falls_back_when_default_instance_is_unavailable(self):
        payload = json.dumps({"results": [{"title": "Result", "url": "https://example.org/"}]}).encode()
        with patch.dict("os.environ", {}, clear=True), \
             patch("clu.tools.web._validate_public_url", return_value="https://search.example"), \
             patch("clu.tools.web._get", side_effect=[OSError("rate limited"), payload]) as get:
            result = WebSearchTool().call({"query": "fallback test"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(get.call_count, 2)
        self.assertIn("baresearch.org", get.call_args_list[0].args[0])
        self.assertIn("anonsearch.win", get.call_args_list[1].args[0])

    def test_configured_endpoint_does_not_silently_fallback(self):
        with patch("clu.tools.web._validate_public_url", return_value="https://search.example"), \
             patch("clu.tools.web._get", side_effect=OSError("down")) as get:
            result = self.tool.call({"query": "explicit endpoint"})
        self.assertEqual(result["status"], "error")
        self.assertEqual(get.call_count, 1)
        self.assertIn("search.example", result["error"])

    def test_a_successful_empty_response_does_not_trigger_fallback(self):
        with patch.dict("os.environ", {}, clear=True), \
             patch("clu.tools.web._validate_public_url", return_value="https://search.example"), \
             patch("clu.tools.web._get", return_value=b'{"results":[]}') as get:
            result = WebSearchTool().call({"query": "no matches"})
        self.assertEqual(result["status"], "no_results")
        self.assertEqual(get.call_count, 1)

    def test_invalid_schema_payload_is_an_error(self):
        with patch("clu.tools.web._validate_public_url", return_value="https://search.example"), patch("clu.tools.web._get", return_value=b'{"unexpected":[]}'):
            result = self.tool.call({"query": "schema"})
        self.assertEqual(result["status"], "error")
        self.assertIn("results array", result["error"])

    def test_rejects_invalid_endpoint_and_arguments(self):
        insecure = WebSearchTool(endpoint="http://search.example")
        self.assertEqual(insecure.call({"query": "test"})["status"], "error")
        self.assertEqual(self.tool.call({"query": " "})["status"], "error")
        self.assertEqual(self.tool.call({"query": "x", "max_results": 99})["status"], "error")

    def test_search_schema_describes_candidates_not_evidence(self):
        description = self.tool.schema["description"]
        self.assertIn("not verified evidence", description)
        self.assertIn("Search errors are distinct", description)

    def test_fetch_extracts_readable_text(self):
        import urllib.request
        body = b"<html><head><title>Test page</title><script>bad()</script></head><body><h1>Hello</h1><p>Useful text</p></body></html>"
        response = Response(body, "text/html", "https://example.com/page")
        with patch("clu.tools.web._validate_public_url", return_value="https://example.com/page"), patch.object(urllib.request.OpenerDirector, "open", return_value=response):
            result = WebFetchTool().call({"url": "https://example.com/page"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["title"], "Test page")
        self.assertIn("Useful text", result["text"])
        self.assertNotIn("bad()", result["text"])

    def test_text_extractor_discards_hidden_elements(self):
        parser = _TextExtractor()
        parser.feed("<title>Page</title><p>Visible</p><script>secret</script><style>css</style>")
        self.assertEqual(parser.title, "Page")
        self.assertIn("Visible", parser.text())
        self.assertNotIn("secret", parser.text())
        self.assertNotIn("css", parser.text())

    def test_url_validation_blocks_local_addresses(self):
        with patch("clu.tools.web.socket.getaddrinfo", return_value=[(None, None, None, None, ("127.0.0.1", 443))]):
            with self.assertRaises(ValueError):
                _validate_public_url("https://localhost/")


if __name__ == "__main__":
    unittest.main()
