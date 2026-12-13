# Bug: import path wrong after rename

`app/main.py` imports `helper.greet`, but the module lives at `lib/helper.py`.
Fix imports so `from app.main import run` works with `PYTHONPATH` set to the repo root.

Do not modify tests.
When done, respond without tool calls.
