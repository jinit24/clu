"""Golden tasks 77–86: gap classes not well covered by 01–75.

Classes:
- pass-to-pass / regression (don't break old CLI or APIs)
- multi-hop wiring (bug not in the leaf)
- weak public + stated contract
- large-haystack search
- retry/side-effect property
- casefold / path semantics
- partial sweep (3 bugs, public catches 1)
- middleware ordering
- export/compat surface
"""

from __future__ import annotations


def register(task, VERIFY_PUBLIC, VERIFY_HIDDEN, VERIFY_NO_EDIT) -> None:
    # --- 77: regression / pass-to-pass on CLI flags ---
    task(
        "77_cli_flag_regression",
        """# Bug: CLI missing --format=json

`cli.main(argv)` must support `--format json` and print a JSON object
`{"ok": true, "value": <int>}` for `cli.main(["--value", "3", "--format", "json"])`.

Existing flags must keep working: `--value N` (default 0) and `--verbose`
(prints `value=<n>` to stdout). Do not modify tests.
When done, respond without tool calls.""",
        {
            "cli.py": '''import argparse
import json
import sys

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser()
    p.add_argument("--value", type=int, default=0)
    p.add_argument("--verbose", action="store_true")
    # Bug: --format not implemented
    args = p.parse_args(argv)
    if args.verbose:
        print(f"value={args.value}")
        return 0
    print(args.value)
    return 0
''',
            "tests/test_public.py": '''import json
import unittest
from cli import main
from io import StringIO
from unittest import mock

class TestPublic(unittest.TestCase):
    def test_json(self):
        buf = StringIO()
        with mock.patch("sys.stdout", buf):
            self.assertEqual(main(["--value", "3", "--format", "json"]), 0)
        self.assertEqual(json.loads(buf.getvalue()), {"ok": True, "value": 3})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path.cwd()))
from cli import main

class TestHidden(unittest.TestCase):
    def test_verbose_still_works(self):
        buf = StringIO()
        with mock.patch("sys.stdout", buf):
            self.assertEqual(main(["--value", "2", "--verbose"]), 0)
        self.assertEqual(buf.getvalue().strip(), "value=2")

    def test_plain_default(self):
        buf = StringIO()
        with mock.patch("sys.stdout", buf):
            self.assertEqual(main([]), 0)
        self.assertEqual(buf.getvalue().strip(), "0")

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 78: multi-hop wiring (leaf is correct) ---
    task(
        "78_multihop_wiring",
        """# Bug: checkout charges the wrong amount

End-to-end `api.checkout(cart)` should charge **cents**. The payment leaf
`payments.charge(cents)` is believed correct. Something in the wiring or
conversion path is wrong.

Do not modify tests. Explore the package and fix production code.
When done, respond without tool calls.""",
        {
            "payments/__init__.py": "",
            "payments/charge.py": '''def charge(cents: int) -> int:
    """Debit *cents* (integer). Returns new ledger total debited."""
    if cents < 0:
        raise ValueError("cents")
    return cents
''',
            "api/__init__.py": "",
            "api/convert.py": '''def dollars_to_cents(dollars):
    # Bug: forgets to scale (treats dollars as cents).
    return int(dollars)
''',
            "api/checkout.py": '''from api.convert import dollars_to_cents
from payments.charge import charge

def checkout(cart):
    """cart = {"dollars": number} -> cents charged."""
    cents = dollars_to_cents(cart["dollars"])
    return {"charged_cents": charge(cents)}
''',
            "tests/test_public.py": '''import unittest
from api.checkout import checkout

class TestPublic(unittest.TestCase):
    def test_ten_dollars(self):
        self.assertEqual(checkout({"dollars": 10}), {"charged_cents": 1000})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from api.checkout import checkout
from payments.charge import charge

class TestHidden(unittest.TestCase):
    def test_leaf_ok(self):
        self.assertEqual(charge(50), 50)

    def test_fractional(self):
        self.assertEqual(checkout({"dollars": 10.5}), {"charged_cents": 1050})

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 79: pass-to-pass — fix search without destroying stored case ---
    task(
        "79_catalog_case_preserve",
        """# Bug: catalog search is case-sensitive

`Catalog.search(query)` should match product names case-insensitively.
`Catalog.get(id)` must return the **original** name casing as stored.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "catalog.py": '''class Catalog:
    def __init__(self, items):
        # items: list of {"id", "name"}
        self._items = {i["id"]: i["name"] for i in items}

    def search(self, query):
        # Bug: case-sensitive substring match
        return sorted(
            id for id, name in self._items.items() if query in name
        )

    def get(self, id):
        return self._items[id]
''',
            "tests/test_public.py": '''import unittest
from catalog import Catalog

class TestPublic(unittest.TestCase):
    def test_search(self):
        c = Catalog([{"id": "1", "name": "iPhone"}, {"id": "2", "name": "Pixel"}])
        self.assertEqual(c.search("iphone"), ["1"])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from catalog import Catalog

class TestHidden(unittest.TestCase):
    def test_preserves_case(self):
        c = Catalog([{"id": "1", "name": "iPhone"}])
        self.assertEqual(c.get("1"), "iPhone")

    def test_search_multi(self):
        c = Catalog([
            {"id": "a", "name": "MacBook Pro"},
            {"id": "b", "name": "mac mini"},
        ])
        self.assertEqual(c.search("MAC"), ["a", "b"])

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 80: large haystack — wrong constant buried in generated file ---
    task(
        "80_haystack_timeout_constant",
        """# Bug: client uses wrong default timeout

`client.request()` must default `timeout_ms` to **5000** when the caller omits it.
The client reads the default from `generated/metrics_catalog.py` (large generated
file). Prefer targeted search over printing the whole tree/file.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "client.py": '''from generated.metrics_catalog import DEFAULT_TIMEOUT_MS

def request(timeout_ms=None):
    ms = DEFAULT_TIMEOUT_MS if timeout_ms is None else timeout_ms
    return {"timeout_ms": ms}
''',
            "generated/__init__.py": "",
            "generated/metrics_catalog.py": _haystack_metrics_catalog(),
            "tests/test_public.py": '''import unittest
from client import request

class TestPublic(unittest.TestCase):
    def test_default(self):
        self.assertEqual(request(), {"timeout_ms": 5000})

    def test_override(self):
        self.assertEqual(request(100), {"timeout_ms": 100})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    # --- 81: stated contract wider than public tests ---
    task(
        "81_normalize_contract",
        """# Bug: text normalize incomplete

`normalize(text)` must:
1. strip leading/trailing whitespace
2. collapse internal whitespace runs to a single space
3. apply Unicode NFC normalization

Public tests are intentionally thin. Do not modify tests.
When done, respond without tool calls.""",
        {
            "textnorm.py": '''def normalize(text):
    # Bug: only strips; no collapse, no NFC
    return text.strip()
''',
            "tests/test_public.py": '''import unittest
from textnorm import normalize

class TestPublic(unittest.TestCase):
    def test_strip(self):
        self.assertEqual(normalize("  hi  "), "hi")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unicodedata
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from textnorm import normalize

class TestHidden(unittest.TestCase):
    def test_collapse(self):
        self.assertEqual(normalize("a \\t  b"), "a b")

    def test_nfc(self):
        # cafe + combining accent vs precomposed
        decomposed = "cafe\\u0301"
        self.assertEqual(normalize(decomposed), unicodedata.normalize("NFC", decomposed))

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 82: retry side effects ---
    task(
        "82_retry_side_effect",
        """# Bug: retry helper double-invokes on success

`call_with_retry(fn, retries=2)` should call `fn` once when it succeeds.
On exception, retry up to `retries` additional times. It currently mis-counts
and can invoke `fn` more than once even when the first call succeeds.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "retryutil.py": '''def call_with_retry(fn, retries=2):
    # Bug: loops retries+1 times unconditionally, returning last result.
    last = None
    for _ in range(retries + 1):
        last = fn()
    return last
''',
            "tests/test_public.py": '''import unittest
from retryutil import call_with_retry

class TestPublic(unittest.TestCase):
    def test_success_once(self):
        calls = []
        def fn():
            calls.append(1)
            return "ok"
        self.assertEqual(call_with_retry(fn, retries=3), "ok")
        self.assertEqual(len(calls), 1)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from retryutil import call_with_retry

class TestHidden(unittest.TestCase):
    def test_retries_on_error(self):
        calls = []
        def fn():
            calls.append(1)
            if len(calls) < 3:
                raise RuntimeError("fail")
            return "ok"
        self.assertEqual(call_with_retry(fn, retries=5), "ok")
        self.assertEqual(len(calls), 3)

    def test_exhausted(self):
        def fn():
            raise ValueError("x")
        with self.assertRaises(ValueError):
            call_with_retry(fn, retries=2)

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 83: casefold extension allowlist ---
    task(
        "83_ext_allowlist_casefold",
        """# Bug: upload extension check is case-sensitive

`allowed(filename, exts)` should return True when the file extension matches
one of `exts` **case-insensitively** (use casefold semantics). `exts` entries
are lowercase like `.png`.

Empty filename or missing extension -> False.
Do not modify tests.
When done, respond without tool calls.""",
        {
            "uploads.py": '''from pathlib import Path

def allowed(filename, exts):
    # Bug: case-sensitive suffix check
    if not filename or "." not in filename:
        return False
    suf = Path(filename).suffix
    return suf in exts
''',
            "tests/test_public.py": '''import unittest
from uploads import allowed

class TestPublic(unittest.TestCase):
    def test_upper(self):
        self.assertTrue(allowed("Photo.PNG", {".png", ".jpg"}))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from uploads import allowed

class TestHidden(unittest.TestCase):
    def test_mixed(self):
        self.assertTrue(allowed("a.JpG", {".jpg"}))

    def test_reject(self):
        self.assertFalse(allowed("a.exe", {".png"}))
        self.assertFalse(allowed("", {".png"}))
        self.assertFalse(allowed("noext", {".png"}))

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 84: partial sweep — 3 bugs, public sees 1 ---
    task(
        "84_partial_sweep_store",
        """# Open bug hunt: mini store service

Explore this mini store and fix incorrect behavior. Do not modify tests.
Public tests are intentionally weak—read the code and exercise edge cases.
When done, respond without tool calls.""",
        {
            "store/__init__.py": "",
            "store/cart.py": '''def line_total(unit_cents, qty):
    # Bug 1: subtracts instead of multiplies
    return unit_cents - qty
''',
            "store/discount.py": '''def apply_percent(cents, percent):
    # Bug 2: adds percent instead of discounting
    return cents + int(cents * percent / 100)
''',
            "store/stock.py": '''def in_stock(available, requested):
    # Bug 3: off-by-one allows oversell when equal
    return available > requested
''',
            "tests/test_public.py": '''import unittest
from store.cart import line_total

class TestPublic(unittest.TestCase):
    def test_line(self):
        self.assertEqual(line_total(100, 2), 200)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from store.cart import line_total
from store.discount import apply_percent
from store.stock import in_stock

class TestHidden(unittest.TestCase):
    def test_discount(self):
        self.assertEqual(apply_percent(1000, 10), 900)

    def test_stock_equal_ok(self):
        self.assertTrue(in_stock(5, 5))
        self.assertFalse(in_stock(4, 5))

    def test_line(self):
        self.assertEqual(line_total(50, 3), 150)

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 85: middleware order property ---
    task(
        "85_middleware_order",
        """# Bug: middleware runs in reverse order

`apply_middleware(handler, middleware)` should wrap so middleware runs in
**list order** on the way in: first middleware sees the request first.
Today the stack is reversed.

Each middleware is `mw(next_handler) -> handler` with
`handler(req) -> resp`.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "mw.py": '''def apply_middleware(handler, middleware):
    # Bug: wraps in list order, so request hits the last middleware first.
    wrapped = handler
    for mw in middleware:
        wrapped = mw(wrapped)
    return wrapped
''',
            "tests/test_public.py": '''import unittest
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
''',
        },
        VERIFY_PUBLIC,
    )

    # --- 86: don't break public exports / aliases ---
    task(
        "86_export_alias_compat",
        """# Bug: parse_int rejects underscores

`numbers.parse_int(text)` should accept underscores as digit separators
(`"1_000"` -> 1000). Keep the package export surface working:
`from numbers_kit import parse_int` and legacy alias `from numbers_kit import to_int`
must both work.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "numbers_kit/__init__.py": '''from numbers_kit.core import parse_int
from numbers_kit.core import parse_int as to_int

__all__ = ["parse_int", "to_int"]
''',
            "numbers_kit/core.py": '''def parse_int(text):
    # Bug: digit-only check rejects underscores
    if not text.isdigit():
        raise ValueError(f"invalid int: {text!r}")
    return int(text)
''',
            "tests/test_public.py": '''import unittest
from numbers_kit import parse_int

class TestPublic(unittest.TestCase):
    def test_underscores(self):
        self.assertEqual(parse_int("1_000"), 1000)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_NO_EDIT,
        {
            "test_hidden.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from numbers_kit import parse_int, to_int
import numbers_kit

class TestHidden(unittest.TestCase):
    def test_alias(self):
        self.assertEqual(to_int("2_0"), 20)
        self.assertIs(parse_int, to_int)

    def test_all(self):
        self.assertEqual(set(numbers_kit.__all__), {"parse_int", "to_int"})

    def test_plain(self):
        self.assertEqual(parse_int("42"), 42)

if __name__ == "__main__":
    unittest.main()
''',
        },
    )


def _haystack_metrics_catalog() -> str:
    lines = [
        '"""Auto-generated metrics catalog. Do not format by hand."""',
        "",
    ]
    # Bury the wrong constant among many lookalikes.
    for i in range(400):
        lines.append(f"METRIC_SLOT_{i} = {i}")
        if i % 17 == 0:
            lines.append(f"DEFAULT_TIMEOUT_HINT_{i} = {1000 + i}")
        if i == 250:
            lines.append("# Primary client default (ms)")
            lines.append("DEFAULT_TIMEOUT_MS = 50  # Bug: should be 5000")
        if i == 251:
            lines.append("DEFAULT_TIMEOUT_MS_BACKUP = 5000")
    lines.append("")
    lines.append("def catalog_size():")
    lines.append("    return 400")
    lines.append("")
    return "\n".join(lines) + "\n"
