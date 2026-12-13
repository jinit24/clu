<p align="center">
  <img src="assets/clu-logo.svg" alt="CLU logo" width="720">
</p>

# Clu

Local coding agent: model proposes tool calls, Clu runs them (bash and more),
feeds results back, stops on a final message.

## Setup

```bash
python3 -m pip install -r requirements.txt
echo 'OPENAI_API_KEY=sk-...' > .env
```

```bash
# demo (no API)
PYTHONPATH=src python3 -m clu.run "Say hello and stop." --model-provider demo --max-loops 1

# OpenAI
set -a; . ./.env; set +a
PYTHONPATH=src python3 -m clu.run "Summarize this repo." \
  --model-provider openai --model gpt-5.6-luna --cwd . --max-loops 10 --max-cost 1.0
```

Useful flags: `--model-provider`, `--model`, `--cwd`, `--max-loops`, `--max-cost`,
`--interactive`, `--session-file`, `--resume`.

```bash
docker compose build && docker compose run --rm clu
PYTHONPATH=src python3 -m unittest discover -s tests
```

## Evals

86 host tasks in `evals/golden/` (easy→hard, real-world, and gap classes). Each task has
`instruction.md`, `fixture/`, `verify.sh`, and often `hidden/` fail-to-pass tests.
Measured agent weak spots: [`evals/WEAK_SPOTS.md`](evals/WEAK_SPOTS.md).
Holdout tasks (anti-overfit re-score): [`evals/holdout.txt`](evals/holdout.txt).

**Hard eval:** official [SWE-sweep](https://github.com/facebookresearch/swe-sweep)
(~4–9% bugs resolved on the public leaderboard). Clone + Clu generate/score:
[`evals/SWE_SWEEP.md`](evals/SWE_SWEEP.md).

```bash
set -a; . ./.env; set +a
PYTHONPATH=src python3 -m clu.evals.golden_cli \
  --suite evals/golden --run-dir evals/runs/golden \
  --model-provider openai --model gpt-5.6-luna --max-loops 20 --max-cost 0.5
```

CI: unit tests + Docker on push/PR. Manual `evals.yml` runs the golden demo provider.

## Features

| Feature | How |
|---------|-----|
| Subagents | `subagent` tool; off with `enable_subagents=False` |
| Hot tools | `~/.clu/tools` or `CLU_TOOLS_DIR` |
| Web | `web_search`, `web_fetch` (public pages; treat as untrusted) |

`web_search` queries a configurable SearXNG JSON endpoint. Set `CLU_SEARXNG_URL` to your own instance (HTTPS recommended); if unset, Clu rotates through several public instances when one is unavailable or blocks JSON output. Public instances may disable JSON output. A search error is reported separately from a successful search with no results. Search results are leads; fetch the page and check the source before relying on claims.
| Sessions | `--interactive --session-file PATH` / `--resume` (JSONL history) |
| Compaction | auto near context limit (request copy only; transcript kept) |
| Schedules | `python -m clu.schedule list\|run\|tick --root schedules` |
| Perf | on by default; `python -m clu.perf`; `~/.clu/perf/events.jsonl`; `CLU_PERF=0` off |
| Crashes | bash refuses deleting `.clu` or the session file; escapes are logged in `~/.clu/crashes/events.jsonl` and replayed once |
| PR fetch | `python -m clu.github_prs --login USER --out DIR` |

## Layout

- `src/clu/agents/` — loop, interactive, subagent
- `src/clu/models/` — OpenAI Responses
- `src/clu/perf/` — call timings
- `src/clu/tools/` — bash, web, schedule, registry
- `src/clu/evals/` — golden runner
- `evals/golden/` — suite fixtures

### Interactive sessions

Interactive conversations are saved automatically as JSONL under `.clu/sessions/` in the current working directory (private local state, ignored by Git). Session names use the first task plus a timestamp. Run `python -m clu.run placeholder --list-sessions` to list sessions, then restore one with `python -m clu.run --interactive --session <name> Continue`. A new session starts automatically if `--session` is omitted. Use `--session-file PATH` for an explicit custom location; `--resume` resumes that file.
