#!/usr/bin/env bash
set -euo pipefail
TASK_DIR="$(cd "$(dirname "$0")" && pwd)"
diff -ru -x __pycache__ -x .pytest_cache -x .mypy_cache -x '*.pyc' -x '*.pyo' "$TASK_DIR/fixture/tests" tests >/dev/null
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s "$TASK_DIR/hidden" -v
