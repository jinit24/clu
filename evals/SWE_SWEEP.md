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
  --model-provider openai --model gpt-6.2-sol \
  --max-loops 80 --max-time 15m --max-cost 5.0 --subagent-max-loops 24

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

`--max-loops` bounds the parent agent. Use `--subagent-max-loops` when workers
need time to reproduce and validate findings. The flag overrides their initial
turn cap without changing their cost limits or follow-up caps.

For an opt-in run, add `--work-items` to `generate` and use a fresh
`--run-dir`. Incomplete runs write `draft.patch` instead of `model.patch`
and exit nonzero. The ledger in `meta.json` records which work was accepted.
A ready submission still needs the official `score` step.

## Run the full suite

From the Clu repository root with the model credential already exported, run:

```bash
PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}" \
  evals/swe-sweep/.venv/bin/harbor run \
  --path evals/swe-sweep/tasks \
  --agent clu.evals.swesweep_harbor_agent:CluSweSweepAgent \
  --jobs-dir evals/runs/swe-sweep-full \
  --n-concurrent 2 --yes
```

The suite runner uses one fresh `gpt-6.2-sol` session per repository, with
75 parent turns, a six-minute agent budget, a $0.35 agent budget, and
20 initial turns per worker. Docker build and verifier time are separate.
Harbor runs the agent in the task environment with local memory and installed
tools disabled, then grades its patch in the official separate verifier.
Use `--include-task-name swe-sweep__click` to smoke
test the setup, and set Harbor's CPU, memory, and storage overrides as needed
for the local Docker VM.

After grading starts, run `sweep info --per-task <job-dir>` from the SWE-sweep
environment for per-repository and aggregate scores.
