<p align="center">
  <img src="assets/clu-logo.svg" alt="CLU logo" width="720">
</p>

# Clu

Clu is a small local software engineering agent. It calls an OpenAI model with
tool schemas, runs shell commands through a bash tool, feeds results back, and
stops when the model returns a final message.

## Quick start

```bash
python3 -m pip install -r requirements.txt
```

Create `.env`:

```bash
OPENAI_API_KEY=sk-...
```

Demo (no API):

```bash
PYTHONPATH=src python3 -m clu.run \
  "Say hello and stop." \
  --model-provider demo \
  --max-loops 1
```

OpenAI:

```bash
set -a; . ./.env; set +a
PYTHONPATH=src python3 -m clu.run \
  "Inspect the current directory and summarize what this project does." \
  --model-provider openai \
  --model gpt-5.6-luna \
  --cwd . \
  --max-loops 10 \
  --max-cost 1.0
```

## Golden eval suite

Primary regression signal: 20 easy–moderate host tasks under `evals/golden/`
(SWE-bench / SWE-sweep inspired). Each task has `instruction.md`, `fixture/`,
`verify.sh`, and often hidden fail-to-pass tests. See `evals/golden/README.md`.

```bash
set -a; . ./.env; set +a
PYTHONPATH=src python3 -m clu.evals.golden_cli \
  --suite evals/golden \
  --run-dir evals/runs/golden \
  --model-provider openai \
  --model gpt-5.6-luna \
  --max-loops 20 \
  --max-cost 0.5
```

Demo runner smoke (no API; does not solve tasks):

```bash
PYTHONPATH=src python3 -m clu.evals.golden_cli \
  --suite evals/golden \
  --run-dir evals/runs/golden-demo \
  --model-provider demo \
  --max-loops 1
```

Regenerate fixtures (rare):

```bash
python3 scripts/build_golden_suite.py
```

## Docker

```bash
docker compose build
docker compose run --rm clu
```

## CI

Unit tests + Docker image build on push/PR. Manual `evals.yml` runs the golden
suite with the demo provider.

## CLI flags

```bash
PYTHONPATH=src python3 -m clu.run TASK [options]
```

- `--model-provider openai|demo`
- `--model gpt-5.6-luna`
- `--cwd PATH`
- `--max-loops N`
- `--max-cost USD`
- `--api-key-env-var OPENAI_API_KEY`

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```

Core paths:

- `src/clu/agents/base_agent.py` — agent loop
- `src/clu/models/openai.py` — Responses API
- `src/clu/tools/bash.py` — shell tool
- `src/clu/evals/golden.py` — golden suite runner
- `evals/golden/` — 20-task suite

## Notes

**Sub-agents.** The main agent can delegate bounded read-only research via
`subagent`. Disable with `build_agent(..., enable_subagents=False)`.

**Hot-loaded tools.** Packages under `~/.clu/tools` (or `CLU_TOOLS_DIR`) are
discovered before each model call.

**Web tools.** Built-in `web_search` / `web_fetch` for public pages; treat
fetched text as untrusted.

**Schedules.** Persist recurring jobs under `./schedules`:

```bash
PYTHONPATH=src python3 -m clu.schedule list --root schedules
PYTHONPATH=src python3 -m clu.schedule run --root schedules --poll 60
PYTHONPATH=src python3 -m clu.schedule tick --root schedules
```
