# Repository-understanding regression tasks

These compact benchmark fixtures exercise behavior that crosses repository
boundaries: CLI/config/client wiring, side-effect boundaries through queue and
dispatch modules, and public API exports across implementation, package
metadata, compatibility, and docs.

Each task has an `instruction.md`, `fixture/` tree to copy into a fresh working
checkout, hidden behavioral checks under `hidden/`, and a `verify.sh` script.
From a copied fixture root, run its corresponding script using the original
task path, for example:

```sh
TASK=/path/to/evals/repo_understanding/01_cli_config_flow
cp -R "$TASK/fixture/." /tmp/candidate/
(cd /tmp/candidate && bash "$TASK/verify.sh")
```

Verifiers confirm fixture public tests are unchanged, run them, then run hidden
end-to-end checks. The untouched fixture is expected to fail hidden checks;
that is the baseline demonstrating the missing feature. Do not run a candidate
on the fixture directory itself.

A harder stateful cross-module task is `04_tool_resume_protocol`: it checks that
session persistence and interactive continuation preserve tool-call/result
pairing and recover safely from partial or corrupt JSONL transcripts.
