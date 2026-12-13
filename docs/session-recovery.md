# Session recovery

Start an interactive run with a session file. Clu prints its full path and a
resume command when the session starts:

```sh
python -m clu.run --interactive --session-file ~/.clu/sessions/project.jsonl "Work on this project"
```

Resume using that path and a follow-up task:

```sh
python -m clu.run --interactive --session-file ~/.clu/sessions/project.jsonl --resume Continue
```

The JSONL file stores prompts, model replies, and tool results; keep it private.
Starting without `--resume` clears an existing file. A damaged final partial
record is discarded on resume. This restores conversation history, not exact
process state: check whether an interrupted tool operation completed before
repeating side effects.

Context compaction is automatic before model requests when the estimated input
is near the model limit. The saved transcript is unchanged. For a forced
compaction handoff, the following dry run summarizes the session without
rewriting it (it requires the configured OpenAI API key):

```sh
PYTHONPATH=src python - <<'PY'
from clu.context.compactor import ContextCompactor
from clu.context.jsonl import JsonlContext
from clu.models.openai import OpenAIModel

history = JsonlContext("~/.clu/sessions/project.jsonl", resume=True).messages()
compactor = ContextCompactor(OpenAIModel())
print(compactor.compact(history, force=True))
print("handoff cost USD:", compactor.cost_usd)
PY
```
