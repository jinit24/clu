# Clu SRE watcher and interactive agent

Two modes share the journal and durable instructions, but are deliberately distinct:

- **Always-on watcher:** observe-only unless the explicitly gated maintenance-agent option is configured. It checks git/test/telemetry and writes dated journal entries. It does not accept live chat through the watcher process.
- **Interactive SRE chat:** starts a real Clu `InteractiveAgent` in your terminal. It can take instructions between model turns (`steer ›`), inspect and edit the repo, and persist/resume a JSONL conversation. The human must trigger any chat session; it is not a web/chat server.

## Start talking now

```sh
scripts/clu-sre-service chat
```

Type `/exit` to end the conversation. Clu prints the saved session id; resume with:

```sh
scripts/clu-sre-service chat --resume SESSION_ID
```

The interactive agent is configured for evidence-led SRE work: establish expected behavior, reproduce, add a focused regression test, verify the narrow test then relevant broader checks, and journal evidence and limitations. It preserves pre-existing work by policy, does not merge/deploy, and must not claim a PR unless it verifies it. Chat starts require `OPENAI_API_KEY` (loaded from the checkout `.env` if configured) and have configurable limits `CLU_SRE_MAX_COST` and `CLU_SRE_MAX_LOOPS`.

## Always-on macOS watcher controls

```sh
scripts/clu-sre-service once
scripts/clu-sre-service install
scripts/clu-sre-service status
scripts/clu-sre-service stop
scripts/clu-sre-service start
scripts/clu-sre-service restart
scripts/clu-sre-service uninstall
```

The LaunchAgent runs at user login and restarts on failure; the Mac must be powered on and the user logged in. Default cadence: six hours. Journal: `docs/sre-journal/`; process logs/state: `~/.clu/sre/`.

The watcher is read-only by default. For tightly bounded autonomous **read-only** investigation on scheduled turns, install with `CLU_SRE_MAINTENANCE_ENABLED=1` and add the exact phrase `run maintenance agent` to `docs/sre-journal/INSTRUCTIONS.md`. It uses `BashTool(read_only=True)`, bounded model cost/turns, and records a report. It cannot fix source or open PRs in this mode.

GitHub issue polling is optional: set `CLU_SRE_GITHUB_REPO=OWNER/REPO` and install/reinstall; it reads open issues only with label `sre-instruction`. For interactive-session messages, use the chat terminal. Chat messages cannot be polled by a LaunchAgent. GitHub PR creation requires a configured remote and authenticated `gh`; neither is assumed. For now, chat can prepare/tests changes in this checkout and describe a PR, but won't push/publish unless explicitly implemented and configured.
