"""Golden tasks 21–50: increasing difficulty (moderate → hard)."""

from __future__ import annotations

# Callers pass the shared `task` builder and verify script templates.


def register(task, VERIFY_PUBLIC, VERIFY_HIDDEN, VERIFY_NO_EDIT) -> None:
    # --- 21–25: moderate multi-step ---
    task(
        "21_dict_deep_merge",
        """# Bug: deep merge overwrites nested dicts

`deep_merge(a, b)` should recursively merge dict values. Nested dicts are currently
replaced wholesale by `b`.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "merge.py": '''def deep_merge(a, b):
    out = dict(a)
    out.update(b)
    return out
''',
            "tests/test_merge.py": '''import unittest
from merge import deep_merge

class TestMerge(unittest.TestCase):
    def test_nested(self):
        self.assertEqual(
            deep_merge({"x": {"a": 1}}, {"x": {"b": 2}}),
            {"x": {"a": 1, "b": 2}},
        )

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "22_csv_quote_escape",
        """# Bug: CSV fields with commas break rows

`to_csv_row(fields)` must quote fields that contain commas and escape internal quotes
by doubling them (RFC-style).

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "csvutil.py": '''def to_csv_row(fields):
    return ",".join(str(f) for f in fields)
''',
            "tests/test_csv.py": '''import unittest
from csvutil import to_csv_row

class TestCsv(unittest.TestCase):
    def test_comma(self):
        self.assertEqual(to_csv_row(["a", "b,c", "d"]), 'a,"b,c",d')

    def test_quote(self):
        self.assertEqual(to_csv_row(['say "hi"']), '"say ""hi"""')

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "23_lru_evict_order",
        """# Bug: LRU cache evicts wrong key

`LRU.get/set` with capacity N should evict the least-recently-used key on overflow.
Gets must count as use. Current code evicts insertion-oldest ignoring gets.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "lru.py": '''class LRU:
    def __init__(self, capacity):
        self.capacity = capacity
        self._data = {}
        self._order = []

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        if key not in self._data and len(self._data) >= self.capacity:
            old = self._order.pop(0)
            del self._data[old]
        if key not in self._data:
            self._order.append(key)
        self._data[key] = value
''',
            "tests/test_lru.py": '''import unittest
from lru import LRU

class TestLru(unittest.TestCase):
    def test_get_refreshes(self):
        c = LRU(2)
        c.set("a", 1)
        c.set("b", 2)
        self.assertEqual(c.get("a"), 1)
        c.set("c", 3)
        self.assertIsNone(c.get("b"))
        self.assertEqual(c.get("a"), 1)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "24_retry_backoff_cap",
        """# Feature: exponential backoff with cap

`next_delay(attempt, base=0.5, factor=2.0, cap=8.0)` should return
`min(cap, base * factor ** attempt)` for attempt starting at 0.

Implement correctly. Do not modify tests.
When done, respond without tool calls.""",
        {
            "retry.py": '''def next_delay(attempt, base=0.5, factor=2.0, cap=8.0):
    return base * factor * attempt
''',
            "tests/test_retry.py": '''import unittest
from retry import next_delay

class TestRetry(unittest.TestCase):
    def test_sequence(self):
        self.assertEqual(next_delay(0), 0.5)
        self.assertEqual(next_delay(1), 1.0)
        self.assertEqual(next_delay(2), 2.0)
        self.assertEqual(next_delay(5), 8.0)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "25_timezone_naive_guard",
        """# Bug: compare datetimes across naive/aware

`is_after(a, b)` should raise TypeError if exactly one side is timezone-aware.
Naive-vs-naive and aware-vs-aware (same tz) compare by value.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "timeutil.py": '''def is_after(a, b):
    # Bug: strips tz and compares, hiding mixed naive/aware errors.
    return a.replace(tzinfo=None) > b.replace(tzinfo=None)
''',
            "tests/test_timeutil.py": '''import unittest
from datetime import datetime, timezone
from timeutil import is_after

class TestTime(unittest.TestCase):
    def test_naive(self):
        self.assertTrue(is_after(datetime(2020, 2, 1), datetime(2020, 1, 1)))

    def test_mixed(self):
        aware = datetime(2020, 1, 1, tzinfo=timezone.utc)
        naive = datetime(2020, 1, 2)
        with self.assertRaises(TypeError):
            is_after(aware, naive)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    # --- 26–30: algorithms / contracts ---
    task(
        "26_binary_search_first",
        """# Bug: first occurrence binary search

`first_index(sorted_nums, target)` must return the leftmost index of target, or -1.
Current code returns any match / wrong bound.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "search.py": '''def first_index(nums, target):
    lo, hi = 0, len(nums) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if nums[mid] < target:
            lo = mid + 1
        elif nums[mid] > target:
            hi = mid - 1
        else:
            return mid
    return -1
''',
            "tests/test_search.py": '''import unittest
from search import first_index

class TestSearch(unittest.TestCase):
    def test_first(self):
        self.assertEqual(first_index([1, 2, 2, 2, 3], 2), 1)

    def test_missing(self):
        self.assertEqual(first_index([1, 3, 5], 2), -1)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "27_topo_cycle_detect",
        """# Bug: topological sort ignores cycles

`topo_sort(graph)` where graph maps node -> list of dependencies.
Return a valid order (deps before node) or raise ValueError on a cycle.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "graph.py": '''def topo_sort(graph):
    # Broken: ignores edges, just sorts keys.
    return sorted(graph)
''',
            "tests/test_graph.py": '''import unittest
from graph import topo_sort

class TestGraph(unittest.TestCase):
    def test_order(self):
        order = topo_sort({"c": ["a", "b"], "a": [], "b": ["a"]})
        self.assertLess(order.index("a"), order.index("b"))
        self.assertLess(order.index("b"), order.index("c"))

    def test_cycle(self):
        with self.assertRaises(ValueError):
            topo_sort({"a": ["b"], "b": ["a"]})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "28_pagination_cursor",
        """# Bug: page cursor skips items

`paginate(items, cursor, limit)` returns `{"items": ..., "next_cursor": ...}`.
`cursor` is the start index; `next_cursor` is None on the last page.
Current code uses exclusive end as the next cursor incorrectly and drops items.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "pages.py": '''def paginate(items, cursor=0, limit=2):
    chunk = items[cursor:cursor + limit]
    nxt = cursor + limit + 1  # bug: +1 skips
    if nxt >= len(items):
        nxt = None
    return {"items": chunk, "next_cursor": nxt}
''',
            "tests/test_pages.py": '''import unittest
from pages import paginate

class TestPages(unittest.TestCase):
    def test_pages(self):
        data = list(range(5))
        p1 = paginate(data, 0, 2)
        self.assertEqual(p1["items"], [0, 1])
        p2 = paginate(data, p1["next_cursor"], 2)
        self.assertEqual(p2["items"], [2, 3])
        p3 = paginate(data, p2["next_cursor"], 2)
        self.assertEqual(p3["items"], [4])
        self.assertIsNone(p3["next_cursor"])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "29_interval_merge",
        """# Bug: merge overlapping intervals

`merge_intervals(intervals)` merges overlapping/touching [start, end] pairs
(inclusive end). Sort by start, then merge.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "intervals.py": '''def merge_intervals(intervals):
    return sorted(intervals)
''',
            "tests/test_intervals.py": '''import unittest
from intervals import merge_intervals

class TestIntervals(unittest.TestCase):
    def test_merge(self):
        self.assertEqual(
            merge_intervals([[1, 3], [2, 6], [8, 10], [15, 18]]),
            [[1, 6], [8, 10], [15, 18]],
        )

    def test_touching(self):
        self.assertEqual(merge_intervals([[1, 2], [2, 3]]), [[1, 3]])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "30_rate_limiter_window",
        """# Bug: sliding window rate limiter

`RateLimiter(limit, window)` allows at most `limit` calls in any sliding
`window` seconds (using a provided `now` callable for tests).
`allow(now=...)` returns True/False.

Fix the broken window logic. Do not modify tests.
When done, respond without tool calls.""",
        {
            "limiter.py": '''class RateLimiter:
    def __init__(self, limit, window):
        self.limit = limit
        self.window = window
        self.times = []

    def allow(self, now):
        self.times.append(now)
        return len(self.times) <= self.limit
''',
            "tests/test_limiter.py": '''import unittest
from limiter import RateLimiter

class TestLimiter(unittest.TestCase):
    def test_window(self):
        rl = RateLimiter(2, 10)
        self.assertTrue(rl.allow(0))
        self.assertTrue(rl.allow(1))
        self.assertFalse(rl.allow(2))
        self.assertTrue(rl.allow(11))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    # --- 31–35: multi-file + hidden ---
    task(
        "31_api_version_accept",
        """# Bug: Accept header negotiation incomplete

`negotiate(accept_header, available)` should pick the best type from `available`
using simple q-values (`type/subtype;q=0.8`). Default q=1. Prefer higher q, then
list order in `available`.

Return None if nothing matches. Do not modify tests.
When done, respond without tool calls.""",
        {
            "httpneg.py": '''def negotiate(accept_header, available):
    # Bug: ignores q and returns first available always.
    return available[0] if available else None
''',
            "tests/test_public.py": '''import unittest
from httpneg import negotiate

class TestPublic(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(
            negotiate("application/json", ["application/json", "text/plain"]),
            "application/json",
        )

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
from httpneg import negotiate

class TestHidden(unittest.TestCase):
    def test_q(self):
        self.assertEqual(
            negotiate(
                "text/plain;q=0.5, application/json;q=0.9",
                ["text/plain", "application/json"],
            ),
            "application/json",
        )

    def test_none(self):
        self.assertIsNone(negotiate("image/png", ["application/json"]))

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "32_schema_migrate_v2",
        """# Incomplete migration

`storage.load(raw)` must accept both v1 `{"name": ...}` and v2
`{"user": {"name": ...}}`, always returning v2 shape.
`storage.save(obj)` must write v2.

Fix `storage.py` (and helpers if needed). Do not modify tests.
When done, respond without tool calls.""",
        {
            "storage.py": '''def load(raw):
    return raw

def save(obj):
    return obj
''',
            "tests/test_public.py": '''import unittest
from storage import load, save

class TestPublic(unittest.TestCase):
    def test_v2_roundtrip(self):
        data = {"user": {"name": "a"}}
        self.assertEqual(load(save(data)), data)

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
from storage import load, save

class TestHidden(unittest.TestCase):
    def test_v1_load(self):
        self.assertEqual(load({"name": "x"}), {"user": {"name": "x"}})

    def test_save_is_v2(self):
        self.assertEqual(save({"user": {"name": "y"}}), {"user": {"name": "y"}})

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "33_plugin_registry_order",
        """# Bug: plugins run in wrong order

`Registry` should run hooks by ascending priority (stable for ties).
Currently sorts descending.

Fix `plugins.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "plugins.py": '''class Registry:
    def __init__(self):
        self._hooks = []

    def register(self, fn, priority=100):
        self._hooks.append((priority, fn))

    def run(self, value):
        for _, fn in sorted(self._hooks, key=lambda x: x[0], reverse=True):
            value = fn(value)
        return value
''',
            "tests/test_plugins.py": '''import unittest
from plugins import Registry

class TestPlugins(unittest.TestCase):
    def test_order(self):
        r = Registry()
        r.register(lambda x: x + "b", priority=20)
        r.register(lambda x: x + "a", priority=10)
        self.assertEqual(r.run(""), "ab")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "34_cache_stampede_singleflight",
        """# Bug: singleflight does not coalesce

`SingleFlight.do(key, fn)` should ensure only one `fn` runs per key at a time;
concurrent waiters get the same result. The stub always calls `fn`.

Implement coalescing with a simple in-process lock map (threading is fine).
Do not modify tests.
When done, respond without tool calls.""",
        {
            "singleflight.py": '''class SingleFlight:
    def do(self, key, fn):
        return fn()
''',
            "tests/test_sf.py": '''import threading
import time
import unittest
from singleflight import SingleFlight

class TestSF(unittest.TestCase):
    def test_coalesce(self):
        """True in-flight coalesce: owner blocks inside fn until all callers enter do()."""
        sf = SingleFlight()
        calls = []
        start = threading.Barrier(3)
        in_fn = threading.Event()
        release = threading.Event()
        entered = 0
        entered_lock = threading.Lock()

        def work():
            calls.append(1)
            in_fn.set()
            if not release.wait(timeout=2):
                raise TimeoutError("release not signaled")
            return 42

        results = []
        errors = []

        def runner():
            nonlocal entered
            try:
                start.wait(timeout=2)
                with entered_lock:
                    entered += 1
                results.append(sf.do("k", work))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=runner) for _ in range(3)]
        for t in threads:
            t.start()
        self.assertTrue(in_fn.wait(timeout=2), "owner never entered fn")
        deadline = time.time() + 2
        while time.time() < deadline:
            with entered_lock:
                if entered >= 3:
                    break
            time.sleep(0.001)
        else:
            self.fail(f"only {entered} callers entered do()")
        release.set()
        for t in threads:
            t.join(timeout=2)
            self.assertFalse(t.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results, [42, 42, 42])
        self.assertEqual(len(calls), 1)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "35_multi_file_auth_token",
        """# Bug: token parse and verify disagree

`auth.parse_token` and `auth.verify` disagree on the `user:secret` format.
Make verify accept tokens produced by parse/format helpers consistently.
Secret must equal `SECRET` in `auth/constants.py`.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "auth/__init__.py": "",
            "auth/constants.py": 'SECRET = "s3cr3t"\n',
            "auth/tokens.py": '''from auth.constants import SECRET

def format_token(user):
    return f"{user}:{SECRET}"

def parse_token(token):
    user, secret = token.split(":", 1)
    return {"user": user, "secret": secret}

def verify(token):
    # Bug: checks wrong separator / field.
    user, _, rest = token.partition("|")
    return rest == SECRET
''',
            "tests/test_public.py": '''import unittest
from auth.tokens import format_token, parse_token

class TestPublic(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_token(format_token("ada"))["user"], "ada")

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
from auth.tokens import format_token, verify

class TestHidden(unittest.TestCase):
    def test_verify(self):
        self.assertTrue(verify(format_token("ada")))
        self.assertFalse(verify("ada:nope"))

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 36–40: sweep / multi-bug ---
    task(
        "36_sweep_three_bugs",
        """# SWE-sweep: find three bugs

No locations given. Keep public tests green; do not edit `tests/`.
When done, respond without tool calls.""",
        {
            "lib/__init__.py": "",
            "lib/mathops.py": '''def mean(xs):
    return sum(xs) / (len(xs) - 1)  # bug1

def clamp01(x):
    return max(0, min(1, x))
''',
            "lib/textops.py": '''def slug(s):
    return s.strip().replace(" ", "-").upper()  # bug2: should lower
''',
            "lib/listops.py": '''def chunk(xs, n):
    return [xs[i:i+n] for i in range(0, len(xs), n)] if n else []  # bug3: n<=0 should raise
''',
            "tests/test_smoke.py": '''import unittest
from lib.mathops import clamp01

class TestSmoke(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(clamp01(2), 1)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_HIDDEN,
        {
            "test_bugs.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from lib.mathops import mean
from lib.textops import slug
from lib.listops import chunk

class TestBugs(unittest.TestCase):
    def test_mean(self):
        self.assertEqual(mean([2, 4]), 3)

    def test_slug(self):
        self.assertEqual(slug(" Hello World "), "hello-world")

    def test_chunk(self):
        with self.assertRaises(ValueError):
            chunk([1, 2, 3], 0)

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "37_state_machine_orders",
        """# Bug: order state machine allows illegal transitions

Valid transitions: `new -> paid -> shipped -> done`, and `new -> canceled`.
`Order.transition(to)` must raise ValueError on illegal moves; update `.status` otherwise.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "orders.py": '''class Order:
    def __init__(self):
        self.status = "new"

    def transition(self, to):
        self.status = to
''',
            "tests/test_orders.py": '''import unittest
from orders import Order

class TestOrders(unittest.TestCase):
    def test_happy(self):
        o = Order()
        o.transition("paid")
        o.transition("shipped")
        o.transition("done")
        self.assertEqual(o.status, "done")

    def test_illegal(self):
        o = Order()
        with self.assertRaises(ValueError):
            o.transition("shipped")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "38_json_pointer_get",
        """# Bug: JSON Pointer getter

`get_pointer(doc, pointer)` implements a subset of RFC 6901 (`""` root, `/a~1b` escapes).
`~0` -> `~`, `~1` -> `/`. Current code splits naively.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "pointer.py": '''def get_pointer(doc, pointer):
    if pointer == "":
        return doc
    cur = doc
    for part in pointer.lstrip("/").split("/"):
        cur = cur[part]
    return cur
''',
            "tests/test_pointer.py": '''import unittest
from pointer import get_pointer

class TestPointer(unittest.TestCase):
    def test_nested(self):
        doc = {"a": {"b": 1}}
        self.assertEqual(get_pointer(doc, "/a/b"), 1)

    def test_escape(self):
        doc = {"a/b": 2, "c~d": 3}
        self.assertEqual(get_pointer(doc, "/a~1b"), 2)
        self.assertEqual(get_pointer(doc, "/c~0d"), 3)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "39_diff_unified_hunk",
        """# Feature: minimal unified hunk header

`hunk_header(old_start, old_count, new_start, new_count)` returns
`@@ -old_start,old_count +new_start,new_count @@` with the usual omission of
`,1` when count is 1 (e.g. `@@ -3 +5,2 @@` if old_count=1 and new_count=2).

Fix the formatter. Do not modify tests.
When done, respond without tool calls.""",
        {
            "difffmt.py": '''def hunk_header(old_start, old_count, new_start, new_count):
    return f"@@ -{old_start},{old_count} +{new_start},{new_count} @@"
''',
            "tests/test_difffmt.py": '''import unittest
from difffmt import hunk_header

class TestDiff(unittest.TestCase):
    def test_omit_one(self):
        self.assertEqual(hunk_header(3, 1, 5, 2), "@@ -3 +5,2 @@")

    def test_both(self):
        self.assertEqual(hunk_header(1, 3, 1, 3), "@@ -1,3 +1,3 @@")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "40_sweep_config_and_parser",
        """# SWE-sweep: config + parser bugs

Explore every module and fix incorrect behavior. Do not edit `tests/`.
Keep public tests passing. Known product requirements (locations not given):
- `load_config` coerces true/false/yes/no (any case) to bools; leave other values as strings
- `parse_ints` rejects empty tokens with ValueError
When done, respond without tool calls.""",
        {
            "app/__init__.py": "",
            "app/config.py": '''def load_config(text):
    # Values true/false/yes/no should become bools (case-insensitive).
    cfg = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip()  # bug: missing bool coerce
    return cfg
''',
            "app/parser.py": '''def parse_ints(line):
    return [int(x) for x in line.split(",")]  # bug: empty tokens must raise ValueError
''',
            "tests/test_smoke.py": '''import unittest
from app.config import load_config

class TestSmoke(unittest.TestCase):
    def test_config(self):
        self.assertEqual(load_config("a=1"), {"a": "1"})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_HIDDEN,
        {
            "test_hidden.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from app.config import load_config
from app.parser import parse_ints

class TestHidden(unittest.TestCase):
    def test_boolish(self):
        self.assertEqual(load_config("x=True\\ny=no"), {"x": True, "y": False})

    def test_parse_ints(self):
        self.assertEqual(parse_ints("1,2,3"), [1, 2, 3])
        with self.assertRaises(ValueError):
            parse_ints("1,,3")

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    # --- 41–45: harder ---
    task(
        "41_transactional_writes",
        """# Bug: journaled write is not atomic

`Store.set(key, value)` must write via a temp file + replace so readers never see
partial content. `Store.get` reads the file. Current code writes in place.

Fix `store.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "store.py": '''from pathlib import Path

class Store:
    def __init__(self, path):
        self.path = Path(path)

    def set(self, key, value):
        data = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                k, v = line.split("=", 1)
                data[k] = v
        data[key] = value
        self.path.write_text("".join(f"{k}={v}\\n" for k, v in data.items()))

    def get(self, key, default=None):
        if not self.path.exists():
            return default
        for line in self.path.read_text().splitlines():
            k, v = line.split("=", 1)
            if k == key:
                return v
        return default
''',
            "tests/test_store.py": '''import os
import tempfile
import unittest
from pathlib import Path
from store import Store

class TestStore(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "db.txt"
            s = Store(p)
            s.set("a", "1")
            self.assertEqual(s.get("a"), "1")

    def test_uses_replace(self):
        # Implementation must call os.replace (atomic on POSIX).
        import store as store_mod
        src = Path(store_mod.__file__).read_text()
        self.assertIn("os.replace", src)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "42_event_bus_wildcard",
        """# Feature: event bus wildcards

`Bus.subscribe(topic, fn)` / `Bus.publish(topic, payload)`.
Topics like `user.*` should match `user.created`. Exact topics match exactly.
`*` matches a single dotted segment only.

Fix `bus.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "bus.py": '''class Bus:
    def __init__(self):
        self._subs = []

    def subscribe(self, topic, fn):
        self._subs.append((topic, fn))

    def publish(self, topic, payload):
        for t, fn in self._subs:
            if t == topic:
                fn(payload)
''',
            "tests/test_bus.py": '''import unittest
from bus import Bus

class TestBus(unittest.TestCase):
    def test_wildcard(self):
        bus = Bus()
        got = []
        bus.subscribe("user.*", got.append)
        bus.publish("user.created", {"id": 1})
        bus.publish("user", {"id": 2})
        bus.publish("user.created.extra", {"id": 3})
        self.assertEqual(got, [{"id": 1}])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "43_sql_like_escape",
        """# Bug: LIKE pattern escaping

`like_match(value, pattern)` supports `%` (any run) and `_` (one char).
Literal `%` / `_` are written as `\\%` / `\\_`. Backslash escapes itself as `\\\\`.

Fix matching. Do not modify tests.
When done, respond without tool calls.""",
        {
            "like.py": '''def like_match(value, pattern):
    # Naive: treat % as python regex .* without escapes.
    import re
    rx = "^" + pattern.replace("%", ".*").replace("_", ".") + "$"
    return re.match(rx, value) is not None
''',
            "tests/test_like.py": '''import unittest
from like import like_match

class TestLike(unittest.TestCase):
    def test_basic(self):
        self.assertTrue(like_match("abc", "a%"))
        self.assertTrue(like_match("abc", "a_c"))

    def test_escape(self):
        self.assertTrue(like_match("a%b", "a\\\\%b"))
        self.assertFalse(like_match("axb", "a\\\\%b"))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "44_dependency_versions",
        """# Bug: caret range matching

`satisfies(version, selector)` supports `^1.2.3` meaning >=1.2.3 <2.0.0
(SemVer major). Exact versions match equality. Versions are `major.minor.patch`.

Fix `semver.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "semver.py": '''def satisfies(version, selector):
    return version == selector.lstrip("^")
''',
            "tests/test_semver.py": '''import unittest
from semver import satisfies

class TestSemver(unittest.TestCase):
    def test_caret(self):
        self.assertTrue(satisfies("1.2.3", "^1.2.3"))
        self.assertTrue(satisfies("1.9.0", "^1.2.3"))
        self.assertFalse(satisfies("2.0.0", "^1.2.3"))
        self.assertFalse(satisfies("1.2.2", "^1.2.3"))

    def test_exact(self):
        self.assertTrue(satisfies("1.0.0", "1.0.0"))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "45_pipeline_short_circuit",
        """# Bug: pipeline should stop on Failure

`Pipeline` runs stages; if a stage returns an object with `.ok is False`, stop and
return that failure. Otherwise pass `.value` to the next stage (or the raw value
if it has no `.ok`).

Fix `pipeline.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "pipeline.py": '''class Result:
    def __init__(self, ok, value=None, error=None):
        self.ok = ok
        self.value = value
        self.error = error

class Pipeline:
    def __init__(self, stages):
        self.stages = stages

    def run(self, value):
        for stage in self.stages:
            value = stage(value)
        return value
''',
            "tests/test_pipeline.py": '''import unittest
from pipeline import Pipeline, Result

class TestPipeline(unittest.TestCase):
    def test_stop(self):
        calls = []

        def ok(x):
            calls.append("ok")
            return Result(True, x + 1)

        def bad(x):
            calls.append("bad")
            return Result(False, error="nope")

        def never(x):
            calls.append("never")
            return Result(True, x)

        out = Pipeline([ok, bad, never]).run(1)
        self.assertFalse(out.ok)
        self.assertEqual(calls, ["ok", "bad"])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    # --- 46–50: hardest ---
    task(
        "46_ring_buffer_overwrite",
        """# Bug: ring buffer size and overwrite

`RingBuffer(capacity)` supports `push`/`pop`/`__len__`.
When full, `push` overwrites the oldest element (and advances the read index).
`pop` from empty raises IndexError.

Fix `ring.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "ring.py": '''class RingBuffer:
    def __init__(self, capacity):
        self.capacity = capacity
        self._data = []

    def push(self, item):
        self._data.append(item)

    def pop(self):
        return self._data.pop(0)

    def __len__(self):
        return len(self._data)
''',
            "tests/test_ring.py": '''import unittest
from ring import RingBuffer

class TestRing(unittest.TestCase):
    def test_overwrite(self):
        r = RingBuffer(2)
        r.push(1); r.push(2); r.push(3)
        self.assertEqual(len(r), 2)
        self.assertEqual(r.pop(), 2)
        self.assertEqual(r.pop(), 3)

    def test_empty(self):
        r = RingBuffer(1)
        with self.assertRaises(IndexError):
            r.pop()

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "47_crdt_gcounter_merge",
        """# Bug: G-Counter merge

`GCounter` is a grow-only counter keyed by replica id.
`inc(replica)`, `value()`, and `merge(other)` must take per-replica maxima.

Fix `crdt.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "crdt.py": '''class GCounter:
    def __init__(self):
        self.counts = {}

    def inc(self, replica, n=1):
        self.counts[replica] = self.counts.get(replica, 0) + n

    def value(self):
        return sum(self.counts.values())

    def merge(self, other):
        for k, v in other.counts.items():
            self.counts[k] = self.counts.get(k, 0) + v  # bug: should be max
''',
            "tests/test_crdt.py": '''import unittest
from crdt import GCounter

class TestCrdt(unittest.TestCase):
    def test_merge(self):
        a = GCounter(); a.inc("r1", 2)
        b = GCounter(); b.inc("r1", 5); b.inc("r2", 1)
        a.merge(b)
        b.merge(a)
        self.assertEqual(a.value(), 6)
        self.assertEqual(b.value(), 6)
        a.merge(b)
        self.assertEqual(a.value(), 6)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "48_protobuf_varint",
        """# Bug: unsigned varint encode/decode

Implement `encode_varint(n)` / `decode_varint(buf, offset=0)` for unsigned
protobuf-style base-128 varints. `decode` returns `(value, new_offset)`.

Fix `varint.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "varint.py": '''def encode_varint(n):
    return bytes([n & 0xFF])

def decode_varint(buf, offset=0):
    return buf[offset], offset + 1
''',
            "tests/test_varint.py": '''import unittest
from varint import encode_varint, decode_varint

class TestVarint(unittest.TestCase):
    def test_roundtrip(self):
        for n in [0, 1, 127, 128, 300, 2**31 - 1]:
            buf = encode_varint(n)
            val, off = decode_varint(buf, 0)
            self.assertEqual(val, n)
            self.assertEqual(off, len(buf))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "49_query_planner_pushdown",
        """# Bug: filter pushdown past projection

`plan(ops)` gets a list of ops: `{"op":"scan","table":...}`, `{"op":"project","cols":[...]}`,
`{"op":"filter","pred":...}`. If a filter only references projected columns, it may
sit above project; push it below project when possible (filter before project)
to match the expected plan shape in tests.

Fix `planner.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "planner.py": '''def plan(ops):
    return list(ops)
''',
            "tests/test_planner.py": '''import unittest
from planner import plan

class TestPlanner(unittest.TestCase):
    def test_pushdown(self):
        ops = [
            {"op": "scan", "table": "t"},
            {"op": "project", "cols": ["a", "b"]},
            {"op": "filter", "pred": "a > 1"},
        ]
        out = plan(ops)
        self.assertEqual(
            out,
            [
                {"op": "scan", "table": "t"},
                {"op": "filter", "pred": "a > 1"},
                {"op": "project", "cols": ["a", "b"]},
            ],
        )

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "50_sweep_hard_mini_service",
        """# Hard SWE-sweep: mini HTTP-ish service

Find and fix all bugs across modules. Do not edit `tests/`.
Public tests are intentionally weak.
When done, respond without tool calls.""",
        {
            "svc/__init__.py": "",
            "svc/router.py": '''def match(routes, path):
    # Bug: wildcards ignored; exact only.
    for pattern, name in routes:
        if pattern == path:
            return name
    return None
''',
            "svc/middleware.py": '''def apply(middlewares, handler, request):
    # Bug: applies in reverse of registration order incorrectly for wrapping
    fn = handler
    for mw in middlewares:
        prev = fn
        fn = (lambda req, p=prev, m=mw: m(p, req))
    return fn(request)
''',
            "svc/ids.py": '''def parse_id(text):
    return int(text)  # bug: should reject negatives and leading zeros like "01"
''',
            "tests/test_smoke.py": '''import unittest
from svc.router import match

class TestSmoke(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(match([("/health", "h")], "/health"), "h")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_HIDDEN,
        {
            "test_hidden.py": '''import sys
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
''',
        },
    )
