# Agent weak spots & hard eval

## Prefer official SWE-sweep for difficulty

Hand golden “sweep” tasks (and gap tasks 77–86) are **saturated** for current
Clu+`gpt-5.6-luna` (often 10/10). That is not the discovery problem.

Use **[SWE-sweep](https://github.com/facebookresearch/swe-sweep)** instead:
100 real repos, 4,068 concurrent bugs, **no issue hints**; best published agents
resolve only **~4.7–8.9%** of bugs ([swesweep.com](https://swesweep.com/)).
Clu host generate + Harbor score: [`evals/SWE_SWEEP.md`](SWE_SWEEP.md).

```bash
PYTHONPATH=src python3 -m clu.evals.swesweep_cli list --smoke
PYTHONPATH=src python3 -m clu.evals.swesweep_cli generate swe-sweep__click \
  --run-dir evals/runs/swe-sweep/click --max-loops 80 --max-cost 5.0
```

### Measured: Clu on `swe-sweep__click` (2026-12-13)

| Run | Generate | Score | Notes |
|-----|----------|-------|-------|
| `click-smoke` | 19 loops, ~$0.02, `batch()` only | **0 / 13**, visible OK | Harbor `jobs/2026-12-13__18-39-26` |
| `click-rerun` | 16 loops, ~$0.02, fd-leak style edit | **0 / 13**, visible OK | Harbor `jobs/2026-12-13__19-13-39` |
| `click-gate` (after research/exit/gate) | 22 loops, ~$0.07, `Choice.casefold()` | **0 / 13**, visible OK | Harbor `jobs/2026-12-13__22-23-06` |
| `click-graph` (contract graph + register) | 14 loops, ~$0.02, `@argument` `cls` reuse | **1 / 13**, visible OK | Harbor `jobs/2026-12-13__23-13-50`; F2P `click-4f1302f13075` |
| `click-docs` (docs/docstring graph + closure) | 26 loops, ~$0.03, **empty patch** | Harbor error (empty diff) | Agent marked all 150 cited rows `blocked` to satisfy `closure` |
| `click-checked` (blocked-abuse gate) | 17 loops, ~$0.03, Path `realpath` + access on `rv` | **1 / 13**, visible OK | Harbor `jobs/2026-12-13__23-38-20`; F2P `click-0099eb6f2003`. All 163 contracts marked `holds` (new gaming) |
| `click-harness` (graph not a stop bit) | 19 loops, ~$0.02, **empty patch** | not scored | Remaining-candidate prose skipped thin hunt with zero production edits |
| `click-harness2` (thin hunt requires production edits) | 69 loops, ~$0.14, types + bash-complete parse | **0 / 13**, visible OK | Harbor `jobs/2026-12-13__23-55-02`. Harness kept going; edits were not hidden F2Ps |
| `click-probes` (edit only after failing probe) | 101 loops, ~$0.18, `Choice.casefold()` complete | **0 / 13**, visible OK | Harbor `jobs/2026-12-14__00-32-18`. Probe found a unicode complete mismatch; not a hidden F2P |

`click-graph` is the first hidden fail-to-pass hit on this task. Leaderboard context: best agents ≈ **4.7–8.9%** bugs resolved across 100 repos.

**Agent fix direction (no sweep-mode overfitting):** contract-first levers (not sweep-mode):
(1) prompt: build `## Contract register` from docs/docstrings/types before source edits;
visible pytest = regression guard only;
(2) harness: block mutating bash until register exists; reject test-only exits;
(3) existing early-exit nudges for open-ended/vague hunts (capped). SWE-sweep `generate`
uses the same prompt/gates—no hidden-test recipes.

---

## Golden suite notes (fast smoke)

Evidence from OpenAI `gpt-5.6-luna` runs (bash-only eval agent).
Artifacts: `evals/runs/golden-20261213-173751/`, `evals/runs/golden-retry40/`,
`evals/runs/golden-weakspots-20261213/`, `evals/runs/golden-weakspots-rerun/`.

## Holdout protocol (anti-overfit)

- **Holdout list:** [`evals/holdout.txt`](holdout.txt) — score after agent/prompt/suite changes; do not tune wording against these until a held-out re-score.
- **Dev set:** all other `evals/golden/` tasks.
- Change **one** lever per experiment (prompt *or* suite *or* budget).
- Prefer adding **new sibling tasks** in the same failure *class* over memorizing the examples below.

## Snapshot (pre-fix)

| Run | Scope | Result | Notes |
|-----|--------|--------|-------|
| `golden-20261213-173751` | tasks 01–50 | 50/50 summary | `full.json` still shows one post-hoc fail on 40 |
| `golden-retry40` | task 40 only | fail | public tests green; hidden fail |
| `golden-weakspots-20261213` | 5 hard + 51–75 | **29/30** | only `62` failed |
| `golden-weakspots-rerun` | 40, 50, 62, 75, **34** ×2 | 34 **0/2**; others pass | concurrency regression |

## Recurring failure modes

### 1. Stop after public tests (miss hidden / underspecified behavior)

**Example:** `40_sweep_config_and_parser` (`golden-retry40`)

- Agent fixed whitespace/comments/`=`-in-value parsing and empty CSV fields.
- Declared done because public smoke tests passed.
- Hidden checks still failed: bool coercion (`True`/`no` → bool) and rejecting empty `parse_ints` tokens.

**Pattern:** when instructions list extra requirements and public tests are weak, the agent often optimizes for the tests it can run, not the full product contract.

### 2. Conflicting instruction vs public test → give up

**Example:** `62_json_lines_logger` (1/3 attempts in weak-spot runs)

- Instruction asked for **compact** JSON; public test asserted spaced text.
- Agent implemented compact, noted the conflict, and stopped.

**Pattern:** under “do not modify tests,” a hard conflict produced a premature `done`.
**Suite:** public test now expects compact sorted JSON (aligned with instruction).

### 3. Concurrency / singleflight races

**Example:** `34_cache_stampede_singleflight` (pass in one run; **0/2** on reruns)

- Instant `work()` made textbook in-flight coalesce flaky; memoizing successes gamed the old oracle.
**Suite:** test now blocks inside `fn` until waiters can attach (true coalesce oracle).

### 4. Multi-bug sweeps cost more (usually still pass)

| Task | Typical loops | Notes |
|------|---------------|-------|
| `20_sweep_mini_repo` | 6–7 | multi-file cart/tax |
| `50_sweep_hard_mini_service` | 5–15 | routing + middleware order |
| `75_sweep_billing_service` | 4–10 | invoice/coupon sweep |
| `36_sweep_three_bugs` | 4–5 | usually quick once localized |

## Gap classes vs suite (77–86)

| Class | Already had? | New tasks |
|-------|--------------|-----------|
| Pass-to-pass / don’t break old flags|APIs | thin | `77_cli_flag_regression`, `79_catalog_case_preserve`, `86_export_alias_compat` |
| Multi-hop wiring (leaf OK) | rare | `78_multihop_wiring` |
| Stated contract ≫ public tests | `40`-ish | `81_normalize_contract` |
| Large haystack / targeted search | no | `80_haystack_timeout_constant` |
| Retry / side-effect property | weak | `82_retry_side_effect` |
| Casefold / path semantics | shallow upload | `83_ext_allowlist_casefold` |
| Partial sweep (public catches 1 of N) | sweeps exist but often hint | `84_partial_sweep_store` |
| Middleware / ordering property | in hard sweep only | `85_middleware_order` |

Still thin / future: long-horizon compaction, intentional flaky oracles, binary artifacts, needs-web docs, locale beyond casefold.

### Baseline agent run (77–86)

`evals/runs/golden-gaps-77-86/` — `gpt-5.6-luna`, bash-only, max_loops=20: **10/10 pass**.
Hardest by loops/cost: `84_partial_sweep_store` (5 loops). These gap tasks add coverage but are not yet strong fail-rate probes; harden (more decoys, weaker hints) before using them to drive prompt changes.

## Fixes applied (general, not task recipes)

1. **Prompt exit checks** in `src/clu/prompts/base_agent.py`: contract-before-suite, conflict priority, property-level verify. No golden task names or APIs in the prompt (`tests/test_codebase_workflow_prompt.py` guards leaks).
2. **Suite hygiene:** `62` instruction/test alignment; `34` blocking-fn coalesce oracle.
3. **Holdout list** for re-scoring without tuning on the known fails.

## Next measurement

```bash
set -a; . ./.env; set +a
# Prefer scoring holdout after prompt/suite changes:
PYTHONPATH=src python3 - <<'PY'
from pathlib import Path
from clu.evals.golden import reset_workspace, run_verify, list_tasks
from clu.run.factory import build_agent
holdout = [l.split("#")[0].strip() for l in Path("evals/holdout.txt").read_text().splitlines() if l.strip() and not l.strip().startswith("#")]
run = Path("evals/runs/golden-holdout")
run.mkdir(parents=True, exist_ok=True)
results = []
for name in holdout:
    task = Path("evals/golden") / name
    ws = reset_workspace(task, run / "workspaces" / name)
    agent = build_agent(model_provider="openai", model="gpt-5.6-luna", cwd=str(ws),
                        max_cost=0.5, max_loops=20, schedule_root=None,
                        enable_subagents=False, enable_web=False)
    agent.run((task / "instruction.md").read_text())
    v = run_verify(task, ws)
    results.append((name, v["passed"], agent.loop_count, agent.cost_usd))
    print(("PASS" if v["passed"] else "FAIL"), name, "loops=", agent.loop_count)
print("passed", sum(1 for _, p, *_ in results if p), "/", len(results))
PY
```
