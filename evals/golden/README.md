# Clu golden suite (20 tasks)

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
PYTHONPATH=src python3 -m clu.evals.golden_cli \
  --suite evals/golden \
  --run-dir evals/runs/golden \
  --model-provider openai \
  --model gpt-5.6-luna \
  --max-loops 20 \
  --max-cost 0.5
```
