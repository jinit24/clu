#!/usr/bin/env bash
set -euo pipefail
TASK_DIR="$(cd "$(dirname "$0")" && pwd)"
for test_file in "$TASK_DIR"/fixture/tests/*.py; do
    diff -u "$test_file" "tests/$(basename "$test_file")" >/dev/null
done
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s "$TASK_DIR/hidden" -v
grep -q -- '--page-size' README.md
grep -q '25' README.md
