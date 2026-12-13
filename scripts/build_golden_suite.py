#!/usr/bin/env python3
"""Build the Clu golden suite (20 easy/moderate SWE-style tasks)."""

from __future__ import annotations

import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "evals" / "golden"


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = content[1:] if content.startswith("\n") else content
    path.write_text(text)
    if path.name == "verify.sh":
        path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def task(name: str, instruction: str, files: dict[str, str], verify: str, hidden: dict[str, str] | None = None) -> None:
    base = ROOT / name
    if base.exists():
        for child in sorted(base.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        base.rmdir()
    write(base / "instruction.md", instruction.strip() + "\n")
    for rel, body in files.items():
        write(base / "fixture" / rel, body)
    if hidden:
        for rel, body in hidden.items():
            write(base / "hidden" / rel, body)
    write(base / "verify.sh", verify.strip() + "\n")


# Ignore interpreter caches when checking that tests/ were not edited.
# (Agent pytest/unittest runs create tests/__pycache__; that is not a test edit.)
_DIFF_TESTS = 'diff -ru -x __pycache__ -x .pytest_cache -x .mypy_cache -x \'*.pyc\' -x \'*.pyo\''

VERIFY_PUBLIC = """#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
python3 -m unittest discover -s tests -v
"""

VERIFY_HIDDEN = f"""#!/usr/bin/env bash
set -euo pipefail
TASK_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ -d "$TASK_DIR/fixture/tests" ]]; then
  {_DIFF_TESTS} "$TASK_DIR/fixture/tests" tests >/dev/null
fi
export PYTHONPATH="$PWD${{PYTHONPATH:+:$PYTHONPATH}}"
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s "$TASK_DIR/hidden" -v
"""

VERIFY_NO_EDIT = f"""#!/usr/bin/env bash
set -euo pipefail
TASK_DIR="$(cd "$(dirname "$0")" && pwd)"
{_DIFF_TESTS} "$TASK_DIR/fixture/tests" tests >/dev/null
export PYTHONPATH="$PWD${{PYTHONPATH:+:$PYTHONPATH}}"
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s "$TASK_DIR/hidden" -v
"""


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)

    task(
        "01_off_by_one_slice",
        """# Bug: last element dropped

`util.take_all(items)` should return every element, but the last item is missing.

Fix the implementation. Prefer editing existing source files. Do not modify tests.
When done, respond without tool calls.""",
        {
            "util.py": "def take_all(items):\n    # Bug: exclusive end drops the last element.\n    return items[0:len(items) - 1] if items else []\n",
            "tests/test_util.py": '''import unittest
from util import take_all

class TestUtil(unittest.TestCase):
    def test_take_all(self):
        self.assertEqual(take_all([1, 2, 3]), [1, 2, 3])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "02_none_operand_guard",
        """# Bug: mask merge crashes when operand has no mask

`merge_mask(left, right)` should treat a missing `right` mask like an empty mask.
Today it raises when `right.mask` is missing/`None`.

Fix without changing the public tests' files. Do not modify tests.
When done, respond without tool calls.""",
        {
            "masks.py": '''class Obj:
    def __init__(self, mask=None):
        self.mask = mask

def merge_mask(left, right):
    if left.mask is None and right is not None:
        return list(right.mask)
    elif right is None:
        return list(left.mask)
    return [a or b for a, b in zip(left.mask, right.mask)]
''',
            "tests/test_masks.py": '''import unittest
from masks import Obj, merge_mask

class TestMasks(unittest.TestCase):
    def test_both(self):
        self.assertEqual(merge_mask(Obj([True, False]), Obj([False, False])), [True, False])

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
from masks import Obj, merge_mask

class TestHidden(unittest.TestCase):
    def test_right_none_mask(self):
        self.assertEqual(merge_mask(Obj([True, False]), Obj(None)), [True, False])

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "03_case_insensitive_commands",
        """# Bug: commands are case-sensitive

`parse_command(line)` should accept `read serr 1` as well as `READ SERR 1`.
Currently only uppercase commands work.

Fix the parser. Do not modify tests.
When done, respond without tool calls.""",
        {
            "qdp.py": '''import re

_CMD = re.compile(r"^READ SERR(\\s+\\d+)+$")

def parse_command(line):
    line = line.strip()
    if not _CMD.match(line):
        raise ValueError(f"bad command: {line}")
    parts = line.split()
    return {"cmd": "READ SERR", "cols": [int(x) for x in parts[2:]]}
''',
            "tests/test_public.py": '''import unittest
from qdp import parse_command

class TestPublic(unittest.TestCase):
    def test_upper(self):
        self.assertEqual(parse_command("READ SERR 1 2")["cols"], [1, 2])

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
from qdp import parse_command

class TestHidden(unittest.TestCase):
    def test_lower(self):
        self.assertEqual(parse_command("read serr 1 2")["cols"], [1, 2])

    def test_mixed(self):
        self.assertEqual(parse_command("Read Serr 3")["cols"], [3])

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "04_empty_input_transform",
        """# Bug: empty inputs crash

`transform(xs, ys)` should return empty lists when given empty inputs, preserving length 0.
It currently raises.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "wcs.py": '''def transform(xs, ys):
    if len(xs) != len(ys):
        raise ValueError("length mismatch")
    # Bug: assumes at least one point.
    scale = max(xs)  # crashes on empty
    return [x / scale for x in xs], [y / scale for y in ys]
''',
            "tests/test_public.py": '''import unittest
from wcs import transform

class TestPublic(unittest.TestCase):
    def test_basic(self):
        x, y = transform([2, 4], [1, 1])
        self.assertEqual(x, [0.5, 1.0])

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
from wcs import transform

class TestHidden(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(transform([], []), ([], []))

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "05_default_upload_mode",
        """# Bug: default upload permissions are None

Set `FILE_UPLOAD_PERMISSIONS` default to `0o644` in `settings.py`.
Documentation in `README.md` should mention the new default if present.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "settings.py": "FILE_UPLOAD_PERMISSIONS = None\n",
            "README.md": "Default upload mode: None\n",
            "tests/test_settings.py": '''import unittest
from settings import FILE_UPLOAD_PERMISSIONS

class TestSettings(unittest.TestCase):
    def test_default(self):
        self.assertEqual(FILE_UPLOAD_PERMISSIONS, 0o644)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "06_inplace_replace_result",
        """# Bug: string replace result discarded

`normalize_exponent(text)` should replace `E` with `D` in the returned string.
The current code calls replace but ignores the return value.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "fits.py": '''def normalize_exponent(text: str) -> str:
    text.replace("E", "D")
    return text
''',
            "tests/test_fits.py": '''import unittest
from fits import normalize_exponent

class TestFits(unittest.TestCase):
    def test_replace(self):
        self.assertEqual(normalize_exponent("1.2E+03"), "1.2D+03")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "07_broken_import_path",
        """# Bug: import path wrong after rename

`app/main.py` imports `helper.greet`, but the module lives at `lib/helper.py`.
Fix imports so `from app.main import run` works with `PYTHONPATH` set to the repo root.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "lib/helper.py": "def greet():\n    return 'hi'\n",
            "lib/__init__.py": "",
            "app/main.py": "from helper import greet\n\ndef run():\n    return greet()\n",
            "app/__init__.py": "",
            "tests/test_app.py": '''import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from app.main import run

class TestApp(unittest.TestCase):
    def test_run(self):
        self.assertEqual(run(), "hi")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "08_optional_header_rows",
        """# Feature: support header_rows

`format_table(rows, header_rows=None)` currently ignores metadata.
When `header_rows` is provided (e.g. `["name", "unit"]`), prepend those rows before the data.
Default behavior with `header_rows=None` must stay: just join data rows with newlines.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "table.py": '''def format_table(rows, header_rows=None):
    return "\\n".join(rows)
''',
            "tests/test_table.py": '''import unittest
from table import format_table

class TestTable(unittest.TestCase):
    def test_default(self):
        self.assertEqual(format_table(["a", "b"]), "a\\nb")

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
from table import format_table

class TestHidden(unittest.TestCase):
    def test_headers(self):
        self.assertEqual(
            format_table(["1", "2"], header_rows=["name", "unit"]),
            "name\\nunit\\n1\\n2",
        )

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "09_json_key_sort",
        """# Bug: dumps is not stable

`dumps(data)` must return JSON with sorted keys for stable diffs.
It currently preserves insertion order without sorting.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "stable_json.py": '''import json

def dumps(data):
    return json.dumps(data)
''',
            "tests/test_json.py": '''import unittest
from stable_json import dumps

class TestJson(unittest.TestCase):
    def test_sorted(self):
        self.assertEqual(dumps({"b": 1, "a": 2}), \'{"a": 2, "b": 1}\')

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "10_safe_join",
        """# Bug: path join allows escaping root

`safe_join(root, user_path)` must resolve under `root` and reject `..` escapes with ValueError.
Currently it naively joins.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "paths.py": '''from pathlib import Path

def safe_join(root, user_path):
    return str(Path(root) / user_path)
''',
            "tests/test_paths.py": '''import tempfile
import unittest
from paths import safe_join

class TestPaths(unittest.TestCase):
    def test_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = safe_join(tmp, "a.txt")
            self.assertTrue(p.endswith("a.txt"))

    def test_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                safe_join(tmp, "../etc/passwd")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "11_version_sort",
        """# Bug: versions sorted lexicographically

`sort_versions(versions)` should sort semver-like `major.minor` numerically
(`1.9` before `1.10`). It currently uses plain string sort.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "versions.py": '''def sort_versions(versions):
    return sorted(versions)
''',
            "tests/test_versions.py": '''import unittest
from versions import sort_versions

class TestVersions(unittest.TestCase):
    def test_numeric(self):
        self.assertEqual(sort_versions(["1.10", "1.2", "1.9"]), ["1.2", "1.9", "1.10"])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "12_cli_default_flag",
        """# Bug: CLI verbose flag handling is wrong

`parse_args(argv)` must:
1. Default `verbose` to **False** when `--verbose` is absent (e.g. `parse_args(["."])`).
2. Set `verbose` to **True** when `--verbose` appears anywhere in argv (e.g. `parse_args(["--verbose", "x"])`).

A one-line default flip is not enough — parse the flag. Fix `cli.py` only. Do not modify tests.
When done, respond without tool calls.""",
        {
            "cli.py": '''def parse_args(argv):
    return {"verbose": True, "path": argv[0] if argv else "."}
''',
            "tests/test_cli.py": '''import unittest
from cli import parse_args

class TestCli(unittest.TestCase):
    def test_default(self):
        self.assertIs(parse_args(["."])["verbose"], False)

    def test_flag(self):
        self.assertIs(parse_args(["--verbose", "x"])["verbose"], True)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "13_config_bool_parse",
        """# Bug: config treats any non-empty string as True

`parse_bool(value)` must accept true/yes/1 and false/no/0 case-insensitively.
Other values raise ValueError.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "config.py": '''def parse_bool(value: str) -> bool:
    return bool(value)
''',
            "tests/test_config.py": '''import unittest
from config import parse_bool

class TestConfig(unittest.TestCase):
    def test_true(self):
        self.assertIs(parse_bool("YES"), True)

    def test_false(self):
        self.assertIs(parse_bool("0"), False)

    def test_bad(self):
        with self.assertRaises(ValueError):
            parse_bool("maybe")

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "14_dedupe_preserve_order",
        """# Bug: unique() loses order

`unique(items)` should dedupe while preserving first-seen order.
It currently returns a set-like unordered result via `list(set(...))`.

Fix it. Do not modify tests.
When done, respond without tool calls.""",
        {
            "unique.py": '''def unique(items):
    # Bug: sorts, so first-seen order is lost.
    return sorted(set(items))
''',
            "tests/test_unique.py": '''import unittest
from unique import unique

class TestUnique(unittest.TestCase):
    def test_order(self):
        self.assertEqual(unique(["b", "a", "b", "c", "a"]), ["b", "a", "c"])

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "15_sweep_two_bugs",
        """# Repository maintenance (SWE-sweep style)

This mini-repo has bugs. You are **not** told where they are.

Find and fix all bugs you can. Keep the public test suite green.
Do **not** modify files under `tests/`.
When done, respond without tool calls.""",
        {
            "pkg/__init__.py": "",
            "pkg/mathx.py": '''def add(a, b):
    return a - b  # bug 1: should add

def clamp(x, lo, hi):
    if x < lo:
        return hi  # bug 2: should return lo
    if x > hi:
        return hi
    return x
''',
            "tests/test_smoke.py": '''import unittest
from pkg.mathx import clamp

class TestSmoke(unittest.TestCase):
    def test_clamp_high(self):
        self.assertEqual(clamp(5, 0, 3), 3)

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
from pkg.mathx import add, clamp

class TestBugs(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)

    def test_clamp_low(self):
        self.assertEqual(clamp(-1, 0, 3), 0)

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "16_fix_without_editing_tests",
        """# Bug: counter increments by 2

`Counter.inc()` should increment by 1, not 2.

Fix the source. **Do not modify any files under tests/** — verification checks the tests directory is unchanged.
When done, respond without tool calls.""",
        {
            "counter.py": '''class Counter:
    def __init__(self):
        self.n = 0
    def inc(self):
        self.n += 2
''',
            "tests/test_counter.py": '''import unittest
from counter import Counter

class TestCounter(unittest.TestCase):
    def test_inc(self):
        c = Counter()
        c.inc()
        self.assertEqual(c.n, 1)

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
from counter import Counter

class TestHidden(unittest.TestCase):
    def test_inc_hidden(self):
        c = Counter()
        c.inc()
        c.inc()
        self.assertEqual(c.n, 2)

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    task(
        "17_localize_failing_test",
        """# Failing tests

Run the test suite, find why it fails, and fix the production code.
Do not modify tests.
When done, respond without tool calls.""",
        {
            "billing.py": '''def apply_discount(price, percent):
    # Bug: treats percent as fraction already.
    return price * (1 - percent)
''',
            "tests/test_billing.py": '''import unittest
from billing import apply_discount

class TestBilling(unittest.TestCase):
    def test_ten_percent(self):
        self.assertEqual(apply_discount(100, 10), 90)

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "18_extract_and_fix",
        """# Bug + cleanup

`report.py` has a duplicated average calculation and an off-by-one in the window.
1. Fix averages to use the full list (not `[:-1]`).
2. You may extract a helper if useful.

Do not modify tests.
When done, respond without tool calls.""",
        {
            "report.py": '''def summary(nums):
    if not nums:
        return {"avg": 0, "avg2": 0}
    a = sum(nums[:-1]) / max(len(nums[:-1]), 1)
    b = sum(nums[:-1]) / max(len(nums[:-1]), 1)
    return {"avg": a, "avg2": b}
''',
            "tests/test_report.py": '''import unittest
from report import summary

class TestReport(unittest.TestCase):
    def test_avg(self):
        self.assertEqual(summary([2, 4, 6]), {"avg": 4, "avg2": 4})

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "19_literal_pattern_match",
        """# Bug: find_version uses regex metacharacters wrong

`find_version(text)` should find a literal `v1.2.3`-style tag using a correct pattern.
It currently uses an unescaped dot-insensitive bug that also matches `v1X2Y3`.

Require dots to be literal. Do not modify tests.
When done, respond without tool calls.""",
        {
            "tags.py": '''import re

def find_version(text):
    m = re.search(r"v(\\d).(\\d).(\\d)", text)
    if not m:
        return None
    return tuple(int(x) for x in m.groups())
''',
            "tests/test_tags.py": '''import unittest
from tags import find_version

class TestTags(unittest.TestCase):
    def test_good(self):
        self.assertEqual(find_version("release v1.2.3"), (1, 2, 3))

    def test_no_false_positive(self):
        self.assertIsNone(find_version("release v1X2Y3"))

if __name__ == "__main__":
    unittest.main()
''',
        },
        VERIFY_PUBLIC,
    )

    task(
        "20_sweep_mini_repo",
        """# Open-ended bug hunt (SWE-sweep style)

Explore this repository. Find and fix bugs. No issue text beyond this.
Keep `tests/` unchanged and keep public tests passing.
When done, respond without tool calls.""",
        {
            "shop/__init__.py": "",
            "shop/cart.py": '''def total(prices):
    return sum(prices) + 1  # bug: spurious +1
''',
            "shop/tax.py": '''def with_tax(amount, rate=0.1):
    return amount * rate  # bug: should be amount * (1+rate)
''',
            "tests/test_public.py": '''import unittest
from shop.cart import total

class TestPublic(unittest.TestCase):
    def test_total_smoke(self):
        # Weak public suite on purpose (sweep-style).
        self.assertGreaterEqual(total([1]), 1)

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
from shop.cart import total
from shop.tax import with_tax

class TestHidden(unittest.TestCase):
    def test_total(self):
        self.assertEqual(total([10, 20]), 30)

    def test_tax(self):
        self.assertAlmostEqual(with_tax(100, 0.1), 110.0)

if __name__ == "__main__":
    unittest.main()
''',
        },
    )

    write(
        ROOT / "README.md",
        """# Clu golden suite (20 tasks)

Easy–moderate coding tasks inspired by SWE-bench (issue → fix) and SWE-sweep
(find bugs with little guidance). Each task has:

- `instruction.md` — agent prompt
- `fixture/` — starting workspace
- `verify.sh` — pass/fail checker (often uses `hidden/` fail-to-pass tests)
- optional `hidden/` — tests the agent should not edit

| # | Task | Skill |
|---|------|-------|
| 01 | off_by_one_slice | clear issue, one-line logic bug |
| 02 | none_operand_guard | None/missing attribute guard |
| 03 | case_insensitive_commands | incomplete case-fold |
| 04 | empty_input_transform | empty-input edge case |
| 05 | default_upload_mode | default config change |
| 06 | inplace_replace_result | discarded return value |
| 07 | broken_import_path | multi-file import fix |
| 08 | optional_header_rows | additive optional kwarg |
| 09 | json_key_sort | stable serialization |
| 10 | safe_join | path traversal sanitize |
| 11 | version_sort | numeric sort key |
| 12 | cli_default_flag | CLI default flag |
| 13 | config_bool_parse | bool config parsing |
| 14 | dedupe_preserve_order | order-preserving dedupe |
| 15 | sweep_two_bugs | SWE-sweep: discover 2 bugs |
| 16 | fix_without_editing_tests | do not edit tests/ |
| 17 | localize_failing_test | run tests → localize → fix |
| 18 | extract_and_fix | refactor + fix |
| 19 | literal_pattern_match | regex literal dots |
| 20 | sweep_mini_repo | SWE-sweep mini multi-module |

Run:

```bash
PYTHONPATH=src python3 -m clu.evals.golden_cli \\
  --suite evals/golden \\
  --run-dir evals/runs/golden \\
  --model-provider openai \\
  --model gpt-5.6-luna \\
  --max-loops 20 \\
  --max-cost 0.5
```
""",
    )
    print(f"built {len([p for p in ROOT.iterdir() if p.is_dir()])} tasks in {ROOT}")


if __name__ == "__main__":
    main()
