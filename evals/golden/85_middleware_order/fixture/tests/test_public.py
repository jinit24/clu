import unittest
from mw import apply_middleware

class TestPublic(unittest.TestCase):
    def test_order(self):
        log = []
        def base(req):
            log.append("base")
            return req
        def mw_a(nxt):
            def h(req):
                log.append("a")
                return nxt(req)
            return h
        def mw_b(nxt):
            def h(req):
                log.append("b")
                return nxt(req)
            return h
        h = apply_middleware(base, [mw_a, mw_b])
        h("x")
        self.assertEqual(log, ["a", "b", "base"])

if __name__ == "__main__":
    unittest.main()
