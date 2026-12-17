# Terminal-Bench evaluation

Harbor provides the task sandbox and official Terminal-Bench verifiers; the
agent is Clu's native `BaseAgent`, using Clu's `OpenAIModel` and shell-tool
schema. Harbor's async terminal is bridged to the Clu tool loop.

## Agent and benchmark prompt policy

The evaluation uses Clu's regular `BaseAgent`, `OpenAIModel`, and shell tool. The
Terminal-Bench adapter supplies one benchmark-level system prompt with generic
execution and verification guidance; each task's canonical instruction is passed
through unchanged. It does not add per-task hints, expected outputs, or task-specific
workflow instructions. This keeps the agent implementation the same while making
the benchmark interface explicit. The adapter/prompt version should be recorded
when comparing results, since system-prompt changes can affect scores.

The prompt asks the agent to verify actual outcomes (including HTTP behavior for
service tasks) and use reproducible calculations rather than guessed numbers.
It does not add image transport: tasks whose essential input is an image may still
be limited by Clu's model/tool multimodal support and should be reported as such.

## Dataset

Download Harbor-format Terminal-Bench 2.0 (89 tasks):

```sh
evals/swe-sweep/.venv/bin/harbor datasets download terminal-bench@2.0 \
  -o evals/terminal-bench
```

## Run

```sh
export OPENAI_API_KEY=...
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
export CLU_MODEL=gpt-6-luna
export CLU_REASONING_EFFORT=max
export CLU_API_TIMEOUT=600   # per-request; default OpenAI client is 60s (too low for luna-max)
export CLU_MAX_COST=10
export CLU_MAX_LOOPS=100

evals/swe-sweep/.venv/bin/harbor run \
  --config evals/terminal-bench/job.yaml \
  --env-file .env \
  -p evals/terminal-bench/terminal-bench \
  -n 5 \
  -o evals/runs/terminal-bench \
  --job-name clu-tb2-luna-max \
  --agent-timeout-multiplier 2 \
  -y
```

Resilience layers for long runs:
1. **`CLU_API_TIMEOUT`** (default 600s) — per OpenAI request budget for luna-max.
2. **`OpenAIModel` retries** (`CLU_MODEL_RETRIES`, exp backoff) — timeouts/5xx/429.
3. **`BaseAgent` retries** (`CLU_AGENT_MODEL_RETRIES`) — second layer so one exhausted
   client retry still does not abort the whole multi-step trial.
4. Harbor **`agent_timeout_multiplier`** — stretches task wall clock (900s → 1800s).
5. Harbor job **`retry.include_exceptions`** — Docker/env start flakes only.

Optional adversarial pairs (opt-in; separate prompts; parent executes, pair
diagnoses/verifies):

```sh
export CLU_TB_ADVERSARIAL_PAIRS=1
# Soft consensus gate is off by default for TB; set to 1 to nudge harder:
# export CLU_TB_REQUIRE_PAIR_CONSENSUS=1
```

Requires Harbor, Docker/Colima, and model credentials. Smoke a few tasks with
`-i task-name` before a full run.

The older `terminal-bench-core/` tree (task.yaml layout) is legacy and is not
compatible with Harbor ≥0.23 without conversion.
