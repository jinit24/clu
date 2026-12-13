import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from svc.router import match
from svc.middleware import apply
from svc.ids import parse_id

class TestHidden(unittest.TestCase):
    def test_wildcard(self):
        routes = [("/api/*", "api"), ("/api/v1", "v1")]
        self.assertEqual(match(routes, "/api/x"), "api")
        # Exact should win if listed first matching exact — use exact route preference:
        routes2 = [("/api/v1", "v1"), ("/api/*", "api")]
        self.assertEqual(match(routes2, "/api/v1"), "v1")

    def test_middleware_order(self):
        # middlewares wrap outward in registration order: first registered is outermost
        order = []

        def mw1(next_fn, req):
            order.append("mw1")
            return next_fn(req + "1")

        def mw2(next_fn, req):
            order.append("mw2")
            return next_fn(req + "2")

        def handler(req):
            order.append("h")
            return req + "h"

        out = apply([mw1, mw2], handler, "")
        self.assertEqual(out, "12h")
        self.assertEqual(order, ["mw1", "mw2", "h"])

    def test_ids(self):
        self.assertEqual(parse_id("42"), 42)
        with self.assertRaises(ValueError):
            parse_id("-1")
        with self.assertRaises(ValueError):
            parse_id("01")

if __name__ == "__main__":
    unittest.main()
