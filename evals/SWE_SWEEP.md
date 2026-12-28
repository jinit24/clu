# Official SWE-sweep (hard eval)

Hand-authored golden “sweep” tasks are saturated for current Clu (~10/10 on gap
tasks). Use **[facebookresearch/SWE-sweep](https://github.com/facebookresearch/swe-sweep)**
for real difficulty: **100 repos · 4,068 bugs · best agents ≈ 4.7–8.9%** bugs
resolved ([leaderboard](https://swesweep.com/)).

## What the agent gets

- Repo at a “maxbug” commit only
- **No** issue text, bug locations, or hints
- Must discover repository-evident bugs and fix them without breaking the
  visible test suite
- Per-bug hidden fail-to-pass tests; task reward `0` if the visible suite regresses

## Setup

```bash
# already cloned at evals/swe-sweep/ when using this checkout's layout
git clone --depth 1 https://github.com/facebookresearch/swe-sweep.git evals/swe-sweep

# scoring needs Harbor + Docker (Colima on macOS)
colima start
cd evals/swe-sweep && (command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh)
uv sync
uv run sweep infra doctor
```

## Clu workflow

```bash
set -a; . ./.env; set +a

# list Python smoke tasks
PYTHONPATH=src python3 -m clu.evals.swesweep_cli list --smoke

# generate a patch on the host (fairplay: web disabled)
PYTHONPATH=src python3 -m clu.evals.swesweep_cli generate swe-sweep__click \
  --run-dir evals/runs/swe-sweep/click \
  --model-provider openai --model gpt-5.6-luna \
  --max-loops 80 --max-cost 5.0

# score with official Harbor verifier (Docker required)
PYTHONPATH=src python3 -m clu.evals.swesweep_cli score swe-sweep__click \
  evals/runs/swe-sweep/click/model.patch
# or: cd evals/swe-sweep && uv run sweep eval swe-sweep__click /abs/path/model.patch
```

## Role vs golden suite

| Suite | Role |
|-------|------|
| `evals/golden/` | Fast host smoke / regression (easy→medium) |
| `evals/swe-sweep/` | Hard discovery benchmark (official tasks) |

Do **not** tune prompts on a single SWE-sweep repo until you hold out others.

For an opt-in run, add `--work-items` to `generate` and use a fresh
`--run-dir`. Incomplete runs write `draft.patch` instead of `model.patch`
and exit nonzero. The ledger in `meta.json` records which work was accepted.
A ready submission still needs the official `score` step.
