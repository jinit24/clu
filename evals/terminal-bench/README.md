# Terminal-Bench evaluation

Harbor provides the task sandbox and official Terminal-Bench verifiers; the
agent is Clu's native `BaseAgent`, using Clu's `OpenAIModel` and shell-tool
schema. Harbor's async terminal is bridged to the Clu tool loop.

Run the full official Terminal-Bench Core v0.1.1 set:

```sh
export OPENAI_API_KEY=...
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
CLU_MODEL=gpt-6-luna harbor run \
  --config evals/terminal-bench/job.yaml \
  --n-concurrent 1 --jobs-dir evals/runs/terminal-bench
```

Requires Harbor (with the Terminal-Bench adapter), Docker, and model credentials.
The agent accepts `CLU_MODEL`, `CLU_MAX_COST` (default `$5`), and
`CLU_MAX_LOOPS` (default 100) as environment variables. Use `--env-file` for
credentials when needed.

Harbor's current releases consume tasks through its package task registry, while
older Harbor builds accept a local `tasks` directory in `datasets`. The supplied
`registry.json` pins Terminal-Bench Core v0.1.1 to the official upstream commit
and provides its task list for Harbor's compatible registry loader.
