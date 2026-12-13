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

50 host tasks in `evals/golden/` (easy→hard; issue→fix + bug-hunt). Each task has
`instruction.md`, `fixture/`, `verify.sh`, and often `hidden/` fail-to-pass tests.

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
| Sessions | `--interactive --session-file PATH` / `--resume` (JSONL history) |
| Compaction | auto near context limit (request copy only; transcript kept) |
| Schedules | `python -m clu.schedule list\|run\|tick --root schedules` |
| PR fetch | `python -m clu.github_prs --login USER --out DIR` |

## Layout

- `src/clu/agents/` — loop, interactive, subagent
- `src/clu/models/` — OpenAI Responses
- `src/clu/tools/` — bash, web, schedule, registry
- `src/clu/evals/` — golden runner
- `evals/golden/` — suite fixtures
