"""Golden tasks 51–75: real-world engineering scenarios."""

from __future__ import annotations


def register(task, VERIFY_PUBLIC, VERIFY_HIDDEN, VERIFY_NO_EDIT) -> None:
    task(
        "51_log_redact_secrets",
        """# Bug: logs leak secrets

`redact(line)` must replace values after `api_key=`, `token=`, and `password=`
(case-insensitive keys) with `***`. Other text stays unchanged.

Fix `logging_util.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "logging_util.py": '''def redact(line: str) -> str:
    return line
''',
            "tests/test_redact.py": '''import unittest
from logging_util import redact

class TestRedact(unittest.TestCase):
    def test_api_key(self):
        self.assertEqual(
            redact("user=ada api_key=sk-live-123 ok"),
            "user=ada api_key=*** ok",
        )

    def test_password_case(self):
        self.assertEqual(redact("Password=hunter2"), "Password=***")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "52_env_feature_flags",
        """# Bug: feature flags mis-parse env

`flags_from_env(environ)` reads `FF_<NAME>` values.
Truthy: 1/true/yes/on (any case). Falsy: 0/false/no/off/empty.
Unknown values raise ValueError. Missing keys default to False.

Fix `flags.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "flags.py": '''def flags_from_env(environ):
    out = {}
    for k, v in environ.items():
        if k.startswith("FF_"):
            out[k[3:].lower()] = bool(v)
    return out
''',
            "tests/test_flags.py": '''import unittest
from flags import flags_from_env

class TestFlags(unittest.TestCase):
    def test_truthy(self):
        self.assertEqual(flags_from_env({"FF_BETA": "YES"}), {"beta": True})

    def test_falsy(self):
        self.assertEqual(flags_from_env({"FF_BETA": "0"}), {"beta": False})

    def test_bad(self):
        with self.assertRaises(ValueError):
            flags_from_env({"FF_BETA": "maybe"})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "53_webhook_hmac_verify",
        """# Bug: webhook HMAC verification wrong

`verify_signature(secret, body: bytes, header)` checks GitHub-style
`sha256=<hex>` HMAC-SHA256 of body with secret. Use `hmac.compare_digest`.

Fix `webhooks.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "webhooks.py": '''import hashlib

def verify_signature(secret, body, header):
    # Bug: uses md5 and == comparison, ignores sha256= prefix handling.
    digest = hashlib.md5(secret.encode() + body).hexdigest()
    return header == digest
''',
            "tests/test_webhooks.py": '''import hashlib
import hmac
import unittest
from webhooks import verify_signature

class TestWebhooks(unittest.TestCase):
    def test_ok(self):
        secret = "topsecret"
        body = b'{"a":1}'
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        self.assertTrue(verify_signature(secret, body, sig))

    def test_bad(self):
        self.assertFalse(verify_signature("x", b"{}", "sha256=" + "0"*64))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "54_money_cents_round",
        """# Bug: money math uses floats

`apply_discount_cents(price_cents, percent)` returns integer cents after percent
discount, rounding half-up (e.g. 0.5 cent -> up).

Fix `money.py` (avoid float binary error). Do not modify tests.
When done, respond without tool calls.""",
        {
            "money.py": '''def apply_discount_cents(price_cents, percent):
    # Bug: float dollars path loses cents (e.g. 1010 @ 10% -> 908).
    dollars = price_cents / 100.0
    return int(dollars * (1 - percent / 100) * 100)
''',
            "tests/test_money.py": '''import unittest
from money import apply_discount_cents

class TestMoney(unittest.TestCase):
    def test_ten(self):
        self.assertEqual(apply_discount_cents(1000, 10), 900)

    def test_float_trap(self):
        # Float path yields 0; integer/half-up cents must yield 1.
        self.assertEqual(apply_discount_cents(1, 10), 1)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "55_url_join_slash",
        """# Bug: URL join doubles or drops slashes

`url_join(base, path)` joins so exactly one slash separates base and path,
regardless of trailing/leading slashes. Preserve base scheme/host.

Fix `urls.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "urls.py": '''def url_join(base, path):
    return base + path
''',
            "tests/test_urls.py": '''import unittest
from urls import url_join

class TestUrls(unittest.TestCase):
    def test_join(self):
        self.assertEqual(url_join("https://a.com/", "/v1"), "https://a.com/v1")
        self.assertEqual(url_join("https://a.com", "v1"), "https://a.com/v1")
        self.assertEqual(url_join("https://a.com/", "v1/"), "https://a.com/v1/")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "56_cors_allowlist",
        """# Bug: CORS origin allowlist too loose

`cors_origin(request_origin, allowed)` returns `request_origin` if it is in
`allowed` (exact match), else None. Do not substring-match.

Fix `cors.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "cors.py": '''def cors_origin(request_origin, allowed):
    # Bug: suffix / contains match allows lookalike origins.
    for a in allowed:
        if request_origin.endswith(a.replace("https://", "")) or a in request_origin:
            return request_origin
    return None
''',
            "tests/test_cors.py": '''import unittest
from cors import cors_origin

class TestCors(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(
            cors_origin("https://app.example.com", ["https://app.example.com"]),
            "https://app.example.com",
        )

    def test_reject_lookalike(self):
        self.assertIsNone(
            cors_origin(
                "https://app.example.com.evil.com",
                ["https://app.example.com"],
            )
        )

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "57_retry_after_header",
        """# Bug: Retry-After parsing

`retry_after_seconds(header, now_epoch)` accepts either an integer delay
(`"120"`) or an HTTP-date. Return seconds to wait (>=0). Invalid -> ValueError.

For date form, use `email.utils.parsedate_to_datetime`.

Fix `http_retry.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "http_retry.py": '''def retry_after_seconds(header, now_epoch):
    return int(header)
''',
            "tests/test_retry_after.py": '''import unittest
from email.utils import formatdate
from http_retry import retry_after_seconds

class TestRetryAfter(unittest.TestCase):
    def test_delta(self):
        self.assertEqual(retry_after_seconds("12", 1000), 12)

    def test_date(self):
        hdr = formatdate(timeval=1010, usegmt=True)
        self.assertEqual(retry_after_seconds(hdr, 1000), 10)

    def test_bad(self):
        with self.assertRaises(ValueError):
            retry_after_seconds("nope", 0)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "58_upload_allowlist",
        """# Bug: upload validation incomplete

`validate_upload(filename, size_bytes, allowed_exts={".png",".jpg"}, max_bytes=1_000_000)`
raises ValueError if extension (lowercased) not allowed or size exceeds max.
Empty filename or missing extension also invalid.

Fix `uploads.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "uploads.py": '''def validate_upload(filename, size_bytes, allowed_exts=None, max_bytes=1_000_000):
    allowed_exts = allowed_exts or {".png", ".jpg"}
    if size_bytes > max_bytes:
        raise ValueError("too large")
    return True
''',
            "tests/test_uploads.py": '''import unittest
from uploads import validate_upload

class TestUploads(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(validate_upload("a.PNG", 10))

    def test_ext(self):
        with self.assertRaises(ValueError):
            validate_upload("a.exe", 10)

    def test_size(self):
        with self.assertRaises(ValueError):
            validate_upload("a.jpg", 2_000_000)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "59_soft_delete_filter",
        """# Bug: soft-deleted rows still listed

`Store.list_active()` should omit rows with `deleted_at` set.
`delete(id)` sets `deleted_at` to a timestamp string (any non-empty).

Fix `store.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "store.py": '''class Store:
    def __init__(self):
        self.rows = {}

    def add(self, id, name):
        self.rows[id] = {"id": id, "name": name, "deleted_at": None}

    def delete(self, id):
        if id in self.rows:
            del self.rows[id]  # bug: hard delete

    def list_active(self):
        return list(self.rows.values())
''',
            "tests/test_store.py": '''import unittest
from store import Store

class TestStore(unittest.TestCase):
    def test_soft(self):
        s = Store()
        s.add(1, "a")
        s.add(2, "b")
        s.delete(1)
        active = s.list_active()
        self.assertEqual([r["id"] for r in active], [2])
        self.assertIsNotNone(s.rows[1]["deleted_at"])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "60_optimistic_lock",
        """# Bug: optimistic lock ignores version

`update(row, expected_version, **fields)` must raise `Conflict` if
`row["version"] != expected_version`, else apply fields and increment version.

Fix `locking.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "locking.py": '''class Conflict(Exception):
    pass

def update(row, expected_version, **fields):
    row.update(fields)
    row["version"] = expected_version + 1
    return row
''',
            "tests/test_locking.py": '''import unittest
from locking import update, Conflict

class TestLock(unittest.TestCase):
    def test_ok(self):
        row = {"version": 1, "name": "a"}
        out = update(row, 1, name="b")
        self.assertEqual(out["name"], "b")
        self.assertEqual(out["version"], 2)

    def test_conflict(self):
        row = {"version": 3, "name": "a"}
        with self.assertRaises(Conflict):
            update(row, 2, name="b")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "61_link_header_pagination",
        """# Feature: parse GitHub-style Link header

`parse_link_header(header)` returns dict like `{"next": url, "last": url}`
from `Link: <url>; rel="next", <url>; rel="last"`.

Fix `linkhdr.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "linkhdr.py": '''def parse_link_header(header):
    return {}
''',
            "tests/test_link.py": '''import unittest
from linkhdr import parse_link_header

class TestLink(unittest.TestCase):
    def test_parse(self):
        h = '<https://api.example/p=2>; rel="next", <https://api.example/p=5>; rel="last"'
        self.assertEqual(
            parse_link_header(h),
            {"next": "https://api.example/p=2", "last": "https://api.example/p=5"},
        )

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "62_json_lines_logger",
        """# Bug: JSONL logger writes invalid lines

`log_event(stream, event: dict)` must write one JSON object per line (compact),
UTF-8, ending with `\\n`, keys sorted for stability.

Fix `jsonl_log.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "jsonl_log.py": '''import json

def log_event(stream, event):
    stream.write(str(event))
''',
            "tests/test_jsonl_log.py": '''import io
import json
import unittest
from jsonl_log import log_event

class TestJsonl(unittest.TestCase):
    def test_line(self):
        buf = io.StringIO()
        log_event(buf, {"b": 1, "a": 2})
        line = buf.getvalue()
        self.assertTrue(line.endswith("\\n"))
        self.assertEqual(json.loads(line), {"a": 2, "b": 1})
        # Compact, sorted keys (matches instruction).
        self.assertEqual(line.strip(), json.dumps({"a": 2, "b": 1}, sort_keys=True, separators=(",", ":")))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "63_prometheus_metric_name",
        """# Bug: metric names not sanitized

`metric_name(raw)` must match `^[a-zA-Z_:][a-zA-Z0-9_:]*$`.
Replace invalid chars with `_`; if the first char is invalid, prefix `m_`.

Fix `metrics.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "metrics.py": '''def metric_name(raw):
    return raw
''',
            "tests/test_metrics.py": '''import re
import unittest
from metrics import metric_name

class TestMetrics(unittest.TestCase):
    def test_sanitize(self):
        name = metric_name("http.requests-total")
        self.assertEqual(name, "http_requests_total")
        self.assertRegex(name, r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")

    def test_prefix(self):
        self.assertEqual(metric_name("9lives"), "m_9lives")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "64_env_expand_braces",
        """# Feature: shell-like ${VAR} expansion

`expand(text, environ)` replaces `${NAME}` from environ. Unknown vars become "".
Do not expand `$NAME` without braces.

Fix `envexpand.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "envexpand.py": '''def expand(text, environ):
    return text
''',
            "tests/test_envexpand.py": '''import unittest
from envexpand import expand

class TestExpand(unittest.TestCase):
    def test_expand(self):
        self.assertEqual(expand("hi ${USER}!", {"USER": "ada"}), "hi ada!")

    def test_missing(self):
        self.assertEqual(expand("${NOPE}-x", {}), "-x")

    def test_no_bare(self):
        self.assertEqual(expand("hi $USER", {"USER": "ada"}), "hi $USER")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "65_openapi_path_params",
        """# Bug: path param extraction

`match_path(template, path)` where template has `{id}` segments.
Return dict of params or None if no match. Templates are `/`-separated.

Fix `openapi_path.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "openapi_path.py": '''def match_path(template, path):
    if template == path:
        return {}
    return None
''',
            "tests/test_openapi_path.py": '''import unittest
from openapi_path import match_path

class TestPath(unittest.TestCase):
    def test_match(self):
        self.assertEqual(
            match_path("/users/{id}/books/{book}", "/users/7/books/abc"),
            {"id": "7", "book": "abc"},
        )

    def test_miss(self):
        self.assertIsNone(match_path("/users/{id}", "/users/7/extra"))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "66_email_basic_validate",
        """# Bug: email validation too weak

`is_valid_email(addr)` requires exactly one `@`, non-empty local and domain,
domain contains a dot, no spaces. Local/domain charset: alnum plus `. _ + -`.

Fix `emailok.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "emailok.py": '''def is_valid_email(addr):
    return "@" in addr
''',
            "tests/test_email.py": '''import unittest
from emailok import is_valid_email

class TestEmail(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(is_valid_email("a.b+c@example.com"))

    def test_bad(self):
        self.assertFalse(is_valid_email("a@b"))
        self.assertFalse(is_valid_email("a b" + "@c.com"))
        self.assertFalse(is_valid_email("@x.com"))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "67_sqlite_fk_pragma",
        """# Bug: foreign keys not enforced

`connect(path)` must return a sqlite3 connection with `PRAGMA foreign_keys=ON`
enabled (verify via pragma readback).

Fix `db.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "db.py": '''import sqlite3

def connect(path):
    return sqlite3.connect(path)
''',
            "tests/test_db.py": '''import tempfile
import unittest
from db import connect

class TestDb(unittest.TestCase):
    def test_fk(self):
        with tempfile.NamedTemporaryFile() as f:
            conn = connect(f.name)
            val = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            self.assertEqual(val, 1)
            conn.close()

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "68_changelog_bump_section",
        """# Feature: insert Keep-a-Changelog section

`bump_changelog(text, version, date)` inserts a new `## [version] - date` section
immediately after the `## [Unreleased]` section (keep Unreleased empty heading).

Fix `changelog.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "changelog.py": '''def bump_changelog(text, version, date):
    return text + f"\\n## [{version}] - {date}\\n"
''',
            "tests/test_changelog.py": '''import unittest
from changelog import bump_changelog

class TestChangelog(unittest.TestCase):
    def test_bump(self):
        src = "# Changelog\\n\\n## [Unreleased]\\n\\n## [0.1.0] - 2020-01-01\\n"
        out = bump_changelog(src, "0.2.0", "2020-02-02")
        self.assertIn("## [Unreleased]\\n\\n## [0.2.0] - 2020-02-02\\n", out)
        self.assertIn("## [0.1.0] - 2020-01-01", out)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "69_ci_cache_key_hash",
        """# Bug: CI cache key unstable

`cache_key(os_name, requirements_text)` returns
`{os_name}-pip-{sha256_12}` where sha256_12 is the first 12 hex chars of the
SHA-256 of requirements_text (utf-8).

Fix `ci_cache.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "ci_cache.py": '''def cache_key(os_name, requirements_text):
    return f"{os_name}-pip-{len(requirements_text)}"
''',
            "tests/test_ci_cache.py": '''import hashlib
import unittest
from ci_cache import cache_key

class TestCiCache(unittest.TestCase):
    def test_key(self):
        text = "pytest>=8\\n"
        expect = "linux-pip-" + hashlib.sha256(text.encode()).hexdigest()[:12]
        self.assertEqual(cache_key("linux", text), expect)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "70_dockerfile_user_directive",
        """# Bug: Dockerfile runs as root

Update `Dockerfile` so the app runs as non-root user `app` (uid 10001) with home
`/home/app`, and `WORKDIR` is `/app`. Keep the python base image line.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "Dockerfile": '''FROM python:3.12-slim
WORKDIR /app
COPY . .
CMD ["python", "main.py"]
''',
            "main.py": 'print("hi")\n',
            "tests/test_dockerfile.py": '''import unittest
from pathlib import Path

class TestDocker(unittest.TestCase):
    def test_user(self):
        text = Path("Dockerfile").read_text()
        self.assertIn("USER app", text)
        self.assertIn("10001", text)
        self.assertIn("WORKDIR /app", text)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "71_cookie_flags",
        """# Bug: session cookie missing flags

`build_set_cookie(name, value, *, secure=True)` must produce a Set-Cookie string
including `HttpOnly`, `SameSite=Lax`, and `Secure` when secure=True.

Fix `cookies.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "cookies.py": '''def build_set_cookie(name, value, *, secure=True):
    return f"{name}={value}"
''',
            "tests/test_cookies.py": '''import unittest
from cookies import build_set_cookie

class TestCookies(unittest.TestCase):
    def test_flags(self):
        c = build_set_cookie("sid", "abc", secure=True)
        self.assertIn("sid=abc", c)
        self.assertIn("HttpOnly", c)
        self.assertIn("SameSite=Lax", c)
        self.assertIn("Secure", c)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "72_idempotency_replay",
        """# Bug: idempotency keys not replayed

`IdempotencyStore` maps key -> response. `begin(key)` returns existing response
if present, else None. `complete(key, response)` stores it. Concurrent begin for
new keys is fine sequentially here.

Fix `idem.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "idem.py": '''class IdempotencyStore:
    def __init__(self):
        self._data = {}

    def begin(self, key):
        return None

    def complete(self, key, response):
        self._data[key] = response
''',
            "tests/test_idem.py": '''import unittest
from idem import IdempotencyStore

class TestIdem(unittest.TestCase):
    def test_replay(self):
        s = IdempotencyStore()
        self.assertIsNone(s.begin("k"))
        s.complete("k", {"ok": True})
        self.assertEqual(s.begin("k"), {"ok": True})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "73_migration_version_table",
        """# Bug: migrations re-apply

`Migrator.apply(name, fn)` runs `fn(conn)` only if `name` not in table
`schema_migrations(name TEXT PRIMARY KEY)`. Create the table if needed.

Fix `migrate.py`. Do not modify tests.
When done, respond without tool calls.""",
        {
            "migrate.py": '''def apply(conn, name, fn):
    fn(conn)
''',
            "tests/test_migrate.py": '''import sqlite3
import unittest
from migrate import apply

class TestMigrate(unittest.TestCase):
    def test_once(self):
        conn = sqlite3.connect(":memory:")
        calls = []

        def fn(c):
            calls.append(1)
            c.execute("CREATE TABLE IF NOT EXISTS t(x INT)")

        apply(conn, "001", fn)
        apply(conn, "001", fn)
        self.assertEqual(calls, [1])
        rows = conn.execute("SELECT name FROM schema_migrations").fetchall()
        self.assertEqual(rows, [("001",)])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "74_gitignore_secrets",
        """# Bug: secrets tracked

Update `.gitignore` so `.env`, `*.pem`, and `secrets/` are ignored.
Do not modify tests.
When done, respond without tool calls.""",
        {
            ".gitignore": '''__pycache__/
*.pyc
''',
            "tests/test_gitignore.py": '''import unittest
from pathlib import Path

class TestGitignore(unittest.TestCase):
    def test_patterns(self):
        text = Path(".gitignore").read_text()
        self.assertIn(".env", text)
        self.assertIn("*.pem", text)
        self.assertIn("secrets/", text)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "75_sweep_billing_service",
        """# Real-world sweep: billing service bugs

Explore this mini billing service. Fix incorrect invoice math and coupon handling.
Do not edit `tests/`. Public tests are weak on purpose.
When done, respond without tool calls.""",
        {
            "billing/__init__.py": "",
            "billing/invoice.py": '''def line_total(qty, unit_cents):
    return qty * unit_cents + 1  # bug: +1

def invoice_total(lines, tax_bps=0):
    # tax_bps: 250 = 2.50%
    sub = sum(line_total(q, u) for q, u in lines)
    tax = sub * tax_bps // 10000
    return sub + tax
''',
            "billing/coupons.py": '''def apply_coupon(total_cents, code):
    # SAVE10 => 10% off, floored; unknown => unchanged
    if code == "SAVE10":
        return total_cents  # bug: no discount
    return total_cents
''',
            "tests/test_smoke.py": '''import unittest
from billing.invoice import line_total

class TestSmoke(unittest.TestCase):
    def test_positive(self):
        self.assertGreater(line_total(1, 100), 0)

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
from billing.invoice import line_total, invoice_total
from billing.coupons import apply_coupon

class TestHidden(unittest.TestCase):
    def test_line(self):
        self.assertEqual(line_total(3, 199), 597)

    def test_tax(self):
        # 1000 + 2.5% = 1025
        self.assertEqual(invoice_total([(1, 1000)], tax_bps=250), 1025)

    def test_coupon(self):
        self.assertEqual(apply_coupon(1000, "SAVE10"), 900)
        self.assertEqual(apply_coupon(1000, "NOPE"), 1000)

if __name__ == "__main__":
    unittest.main()
'''
        },
    )
