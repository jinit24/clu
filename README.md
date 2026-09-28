<p align="center">
  <img src="assets/clu-logo.svg" alt="CLU logo" width="720">
</p>

# Clu

Clu is a small local software engineering agent. It sends a task to an
OpenAI model, asks the model to respond with structured JSON, executes requested
shell commands through a bash tool, feeds tool results back into the model, and
collects the final repository patch.

The repo also includes a SWE-bench adapter, so you can run Clu against a single
SWE-bench instance such as `astropy__astropy-12907` and write a prediction JSONL.

## Quick Start

From the repo root:

```bash
python3 -m pip install -r requirements.txt
```

Create `.env` with your API key:

```bash
OPENAI_API_KEY=sk-...
```

Run the local CLI in demo mode first. This does not call the OpenAI API.

```bash
PYTHONPATH=src python3 -m clu.run \
  "Say hello and stop." \
  --model-provider demo \
  --max-loops 1
```

Run with OpenAI:

```bash
set -a; . ./.env; set +a; PYTHONPATH=src python3 -m clu.run \
  "Inspect the current directory and summarize what this project does." \
  --model-provider openai \
  --model gpt-5.6-luna \
  --cwd . \
  --max-loops 10 \
  --max-cost 1.0
```

## Run the Astropy SWE-bench Instance

This repository already has the Astropy instance at:

```text
evals/datasets/astropy__astropy-12907.json
```

Run Clu on it:

```bash
set -a; . ./.env; set +a; PYTHONPATH=src python3 -m clu.adapters.swebench_cli \
  --instance-json evals/datasets/astropy__astropy-12907.json \
  --checkout-root evals/checkouts \
  --predictions-path evals/runs/astropy-smoke.predictions.jsonl \
  --model-provider openai \
  --model gpt-5.6-luna \
  --max-loops 50 \
  --max-cost 1.0
```

For a no-API smoke test:

```bash
PYTHONPATH=src python3 -m clu.adapters.swebench_cli \
  --instance-json evals/datasets/astropy__astropy-12907.json \
  --checkout-root evals/checkouts \
  --predictions-path evals/runs/astropy-demo.predictions.jsonl \
  --model-provider demo \
  --max-loops 1
```

## Docker

The Docker setup packages the local Clu runner and SWE-bench single-instance
adapter. It is useful for reproducing the agent loop in a clean Python
environment while keeping generated checkouts and prediction files on your host
machine.

Build the image:

```bash
docker compose build
```

Run the no-API demo:

```bash
docker compose run --rm clu
```

Run a local task with OpenAI:

```bash
docker compose run --rm clu python -m clu.run \
  "Inspect the current directory and summarize what this project does." \
  --model-provider openai \
  --model gpt-5.6-luna \
  --cwd /app \
  --max-loops 10 \
  --max-cost 1.0
```

Run the Astropy SWE-bench instance:

```bash
docker compose run --rm clu python -m clu.adapters.swebench_cli \
  --instance-json evals/datasets/astropy__astropy-12907.json \
  --checkout-root evals/checkouts \
  --predictions-path evals/runs/astropy-smoke.predictions.jsonl \
  --model-provider openai \
  --model gpt-5.6-luna \
  --max-loops 50 \
  --max-cost 1.0
```

The compose service reads `.env`, mounts the repository at `/app`, and sets
`PYTHONPATH=/app/src`. The `.dockerignore` file excludes local secrets,
virtualenvs, generated SWE-bench checkouts, and run outputs from image builds.

### Run SWE-bench Verified Instances

Clu's current SWE-bench adapter runs one instance JSON at a time. To evaluate
Verified tasks, put instance JSON files under `evals/datasets/verified/` and run
the same CLI for each file.

One Verified instance:

```bash
docker compose run --rm clu python -m clu.adapters.swebench_cli \
  --instance-json evals/datasets/verified/<instance-id>.json \
  --checkout-root evals/checkouts \
  --predictions-path evals/runs/verified.predictions.jsonl \
  --model-provider openai \
  --model gpt-5.6-luna \
  --max-loops 50 \
  --max-cost 1.0
```

All local Verified JSON files:

```bash
mkdir -p evals/runs
rm -f evals/runs/verified.predictions.jsonl

for instance_json in evals/datasets/verified/*.json; do
  docker compose run --rm clu python -m clu.adapters.swebench_cli \
    --instance-json "$instance_json" \
    --checkout-root evals/checkouts \
    --predictions-path evals/runs/verified.predictions.jsonl \
    --model-provider openai \
    --model gpt-5.6-luna \
    --max-loops 50 \
    --max-cost 1.0
done
```

The output file is a SWE-bench prediction JSONL. Official resolved/unresolved
scoring still needs the official SWE-bench harness, called out below.

## CI/CD

GitHub Actions runs two default checks on pushes and pull requests:

- Unit tests on Python 3.12.
- Docker image build.

There is also a manual `workflow_dispatch` smoke test for the no-API Astropy
SWE-bench demo. It does not call OpenAI and is disabled by default so CI does
not spend API budget unexpectedly.

## What Happens During a Run

Clu runs a simple loop:

1. Add the system prompt and user task to the model context.
2. Call the model with native tool schemas, including `bash`.
3. Prefer native Responses API `function_call` output items.
4. Fall back to parsing JSON-in-text tool calls for older or messy responses.
5. Execute requested tool calls.
6. Add tool results back to context.
7. Repeat until the model returns a final assistant message with no tool calls,
   the loop limit is reached, or the cost limit is reached.

The preferred path is native tool calling. Internally Clu normalizes native
function calls into this shape before execution:

```json
{
  "role": "assistant",
  "content": "",
  "evidence": "Need to inspect the relevant files before editing.",
  "tool_calls": [
    {
      "name": "bash",
      "call_id": "call_123",
      "args": {
        "command": "pwd && ls"
      }
    }
  ]
}
```

For compatibility, Clu can still parse JSON-in-text responses in the same
shape. Native tool calling is more reliable because the SDK returns structured
function-call items instead of asking Clu to guess which part of assistant text
contains the command.

`evidence` is a concise observable basis for the next action. It is not hidden
reasoning. Good evidence says what the model has seen or needs to verify, such
as "Need to inspect separable.py before editing" or "The previous test failed in
_separable for nested CompoundModel."

When the model is done, it should return:

```json
{
  "role": "assistant",
  "content": "done",
  "evidence": "The requested change is complete and verified."
}
```

## Output Guide

The local CLI prints JSON:

```json
{
  "result": {
    "role": "assistant",
    "content": "done",
    "evidence": "The requested change is complete and verified."
  },
  "cost_usd": 0.01,
  "loops": 4,
  "tool_calls": [
    {
      "name": "bash",
      "args": {
        "command": "pytest -q"
      },
      "content": {
        "exit_code": 0,
        "stdout": "...",
        "stderr": "",
        "timed_out": false
      }
    }
  ]
}
```

The SWE-bench CLI prints:

```json
{
  "agent_result": {
    "role": "assistant",
    "content": "done",
    "evidence": "The patch was applied and tests passed."
  },
  "prediction": {
    "instance_id": "astropy__astropy-12907",
    "model_name_or_path": "clu",
    "model_patch": "diff --git ..."
  },
  "cost_usd": 0.01,
  "loops": 8,
  "tool_calls": [],
  "repo_dir": "evals/checkouts/astropy__astropy-12907"
}
```

Important fields:

- `agent_result`: the final model message.
- `prediction.model_patch`: the `git diff --binary` collected from the checkout.
- `cost_usd`: estimated model cost from API usage tokens.
- `loops`: number of model calls made.
- `tool_calls`: commands Clu executed and their outputs.
- `repo_dir`: checkout where the agent worked.

## Model Settings

`OpenAIModel` defaults to:

- Responses API via the Python SDK.
- `reasoning={"effort": "low"}` unless a caller overrides it.
- Native Responses API function calling for tools exposed by the agent.
- JSON-in-text tool-call parsing only as a fallback.

Low reasoning effort keeps runs cheaper and faster. The agent relies on tool
feedback and tests for grounding, so a lower effort setting is a reasonable
default for iterative local repair loops.

## Key CLI Flags

Local CLI:

```bash
PYTHONPATH=src python3 -m clu.run TASK [options]
```

Useful options:

- `--model-provider openai|demo`: use the real OpenAI model or the local demo model.
- `--model gpt-5.6-luna`: model name sent to the API.
- `--api-key-env-var OPENAI_API_KEY`: environment variable used for the API key.
- `--cwd PATH`: working directory for bash tool calls.
- `--max-loops N`: maximum model calls before stopping.
- `--max-cost USD`: maximum estimated API cost before stopping.

SWE-bench CLI:

```bash
PYTHONPATH=src python3 -m clu.adapters.swebench_cli [options]
```

Required inputs:

- `--instance-json PATH`: SWE-bench instance JSON.
- one of:
  - `--checkout-root DIR`: clone/reset the checkout under this directory.
  - `--repo-dir DIR`: use an existing checkout directly.

Useful outputs:

- `--predictions-path PATH`: append a SWE-bench prediction JSONL line.
- `--model-name-or-path clu`: value written to the prediction.

## TODO: Official SWE-bench Docker Evaluation

The local SWE-bench CLI is for generating patches and prediction JSONL. It runs
the agent directly in a checkout, so the Docker setup above improves
reproducibility of the solve loop but still is not the official benchmark
scoring harness.

Add a separate Docker-backed evaluation path later:

- Install or vendor the official SWE-bench harness.
- Build or pull the task-specific SWE-bench Docker image.
- Apply `prediction.model_patch` inside the harness environment.
- Run the official test command in Docker.
- Report resolved/unresolved separately from the local agent run.

This matters because official benchmark scoring uses prepared Docker
environments, not the ad hoc local `.venv` used while Clu is solving.

## Troubleshooting

### `loops` is `1`

The agent only continues when the parsed model message has top-level
`tool_calls`. If the model returns prose, malformed JSON, or a final message,
the run ends after one loop.

Current Clu also handles the common failure where the model nests a tool-call
JSON object inside `content`. If `loops` is still `1`, inspect `agent_result`:

- If it has `tool_calls`, the tool should have run.
- If `content` contains text instead of JSON, the model did not follow the
  tool-call contract.
- If `content` is `done`, the model decided it was finished.

### `prediction.model_patch` is empty

The SWE-bench adapter writes the prediction from `git diff --binary` in
`repo_dir`. Empty patch means the checkout has no uncommitted changes.

Check:

```bash
git -C evals/checkouts/astropy__astropy-12907 status --short
git -C evals/checkouts/astropy__astropy-12907 diff --stat
```

Common causes:

- The model never executed edit commands.
- The model edited the wrong directory.
- The checkout was reset after edits.
- The model concluded early.

### API key error

If you see `OPENAI_API_KEY is required`, load `.env` before running:

```bash
set -a; . ./.env; set +a
```

Or pass a different environment variable:

```bash
PYTHONPATH=src python3 -m clu.run "task" \
  --api-key-env-var CLU_OPENAI_API_KEY
```

### Cost limit reached

Increase the budget:

```bash
--max-cost 5.0
```

Cost is estimated from API usage tokens. Lower `--max-loops` or keep
`reasoning_effort` low to reduce spend.

### Loop limit reached

Increase the loop count:

```bash
--max-loops 100
```

If the agent repeatedly inspects without editing, the model is not converging.
Use a narrower task or inspect `tool_calls` to see where it is stuck.

### Shell command timed out

`BashTool` has a per-command timeout. Prefer targeted tests and searches over
large unbounded commands. For Astropy, run focused tests first, then broader
tests after the patch is in place.

## Development

Run the test suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```

Run a focused test file:

```bash
PYTHONPATH=src python3 -m unittest tests.test_openai_model
```

The most important files:

- `src/clu/agents/base_agent.py`: agent loop and tool execution.
- `src/clu/models/openai.py`: OpenAI Responses API wrapper and response parser.
- `src/clu/tools/bash.py`: bash tool implementation.
- `src/clu/prompts/base_agent.py`: model contract for JSON tool calls.
- `src/clu/adapters/swebench.py`: checkout, task construction, patch collection.
- `src/clu/adapters/swebench_cli.py`: command-line SWE-bench runner.

## Design Notes

Clu intentionally keeps the control loop small:

- The model proposes actions as JSON.
- The agent executes only known tools.
- Tool outputs are fed back as context.
- SWE-bench predictions are generated from the repository diff, not from model
  prose.

This makes failures easy to debug. If a run fails, inspect the JSON output:
first `agent_result`, then `tool_calls`, then `repo_dir`, then the git diff.
