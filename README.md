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
- `src/clu/tools/` — bash, web, schedule, registry, repo_bug_map
- `src/clu/evals/` — golden runner
- `evals/golden/` — suite fixtures

## Long-running task examples

In-repo demos for open-ended, multi-step Clu runs (UI + logic + tests)—not eval
fixtures:

| App | Path |
|-----|------|
| Bond yields editorial site | `bond-rates-at-home/` |
| Boat docking game + physics tests | `harbor-docking/` |

```bash
# from this checkout, with API key loaded
PYTHONPATH=src python3 -m clu.run --interactive --display terminal \
  --cwd harbor-docking \
  --max-loops 200 --max-cost 20 \
  "Improve docking feel, keep tests green, document how to play."

python3 -m http.server 8000 --directory harbor-docking
node --test harbor-docking/tests/*.test.mjs
```

Raise `--max-loops` / `--max-cost` vs one-shot questions; prefer `--interactive`
so you can steer. See each app’s README for details.

### Interactive sessions

Interactive conversations are saved automatically as JSONL under `.clu/sessions/` at the git root of the directory you launched from (private local state, ignored by Git). The `clu` command sets `CLU_ROOT` and keeps those sessions in the clu checkout, so the same names work from any directory. Tool commands still run in the directory where you started `clu`. Type `/help` in a running session for local commands: `/status`, `/diff`, `/compact`, `/checkpoint`, `/resume [query]`, `/new`, and `/exit` (also `/quit`). `clu --version` prints the CLI version; `clu --search-sessions QUERY` filters saved conversations. Run `clu` to start an interactive conversation, `clu /resume` (or `clu --resume-session [search text]`) to find and resume a previous one, and `clu --list-sessions` to list saved sessions. Use `clu --resume-latest` to reopen the most recently updated one. In a running chat, `/help`, `/status`, and `/checkpoint` are available; `/resume` prints the resume command. Use `--session-file PATH --resume-file` for explicit JSONL history.

### Local operations dashboard

Clu can build a local HTML dashboard from its performance and crash event logs:

```sh
python -m clu.dashboard --output clu-dashboard.html
```

By default, performance events are written to `~/.clu/perf/events.jsonl` and
crashes to `~/.clu/crashes/events.jsonl`. Set `CLU_PERF_DIR` and
`CLU_CRASHES_DIR` to change these locations, or set `CLU_PERF=0` to disable
performance recording. Events are local and do not include prompts or model
responses. Existing performance event attributes can include tool argument
previews, so protect the log as local operational data. Satisfaction is shown
as not measured because Clu has no explicit feedback signal. CPU and memory
sampling are not continuously collected; do not interpret unavailable values
as zero. Dashboard counts represent observed events only.


### Repository bug research

The `repo_bug_map` tool provides a bounded, read-only map of source, tests, docs,
likely system boundaries, bug-family cues, and L1/L2/L3 validation suggestions.
Use it as reusable investigation context—not as a bug detector: verify expected
behavior from repository contracts and validate candidates against observed
behavior. Keyword matches are navigation hints only.

## Optional MCP integrations

Connect explicitly configured [Model Context Protocol](https://modelcontextprotocol.io/) servers with `clu --mcp-config ~/.config/clu/mcp.json` or `CLU_MCP_CONFIG`. Install MCP support using `pip install -e '.[mcp]'`. Configured servers run as child processes with your operating-system permissions; only configure trusted servers and apply your own filesystem/network restrictions. See [docs/mcp.md](docs/mcp.md) for configuration, lifecycle, and security guidance. Development and pull-request workflow: [docs/development.md](docs/development.md).
