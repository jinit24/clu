import unittest
from unittest.mock import patch

from clu.tools.web import WebFetchTool, WebSearchTool, _BingResults, _TextExtractor, _validate_public_url


class WebToolTests(unittest.TestCase):
    def test_search_extracts_result_urls_titles_and_snippets(self):
        html = b'''<li class="b_algo"><h2><a href="https://example.org/docs">Example docs</a></h2><p class="b_lineclamp2">Useful <b>documentation</b> here</p></li>'''
        with patch("clu.tools.web._get", return_value=html):
            result = WebSearchTool().call({"query": "example docs"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["results"][0]["url"], "https://example.org/docs")
        self.assertEqual(result["results"][0]["title"], "Example docs")
        self.assertIn("documentation", result["results"][0]["snippet"])


    def test_search_discards_unrelated_results(self):
        html = b'''<li class="b_algo"><h2><a href="https://example.org/">Unrelated page</a></h2><p class="b_lineclamp2">A topic with nothing in common</p></li>'''
        with patch("clu.tools.web._get", return_value=html):
            result = WebSearchTool().call({"query": "volcanology"})
        self.assertEqual(result["status"], "no_results")

    def test_bing_parser_decodes_redirected_target(self):
        import base64
        from urllib.parse import quote
        target = "https://docs.python.org/3/library/urllib.request.html"
        encoded = "a1" + base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
        markup = f'<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u={quote(encoded)}">Python urllib documentation</a></h2><p class="b_lineclamp2">Python documentation request</p></li>'
        parser = _BingResults()
        parser.feed(markup)
        self.assertEqual(parser.results[0]["url"], target)
        self.assertEqual(parser.results[0]["title"], "Python urllib documentation")

    def test_fetch_extracts_visible_content_and_title(self):
        with patch("clu.tools.web._validate_public_url", return_value="https://example.org/"):
            with patch("clu.tools.web._get", return_value=b'<html><title>Docs</title><script>secret()</script><h1>Hello</h1><p>Readable text.</p></html>'):
                result = WebFetchTool().call({"url": "https://example.org/"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["title"], "Docs")
        self.assertIn("Readable text", result["text"])
        self.assertNotIn("secret", result["text"])

    def test_blocks_local_urls(self):
        for url in ("file:///etc/passwd", "http://127.0.0.1/", "https://user:password@example.com/"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    _validate_public_url(url)

    def test_invalid_search_and_fetch_arguments(self):
        self.assertEqual(WebSearchTool().call({"query": " "})["status"], "error")
        self.assertEqual(WebSearchTool().call({"query": "x", "max_results": 9})["status"], "error")
        self.assertEqual(WebFetchTool().call({"url": "javascript:alert(1)"})["status"], "error")

    def test_html_text_extractor_ignores_script(self):
        parser = _TextExtractor()
        parser.feed('<title> API Docs </title><p>Useful text</p><script>do not show</script>')
        self.assertEqual(parser.title, "API Docs")
        self.assertIn("Useful text", parser.text())
        self.assertNotIn("do not show", parser.text())


if __name__ == "__main__":
    unittest.main()
