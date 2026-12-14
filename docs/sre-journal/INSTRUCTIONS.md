# SRE watcher instructions inbox

Put durable instructions for the Clu SRE agent below. The watcher records them in its journal. Maintenance work requires explicit opt-in using `CLU_SRE_MAINTENANCE_ENABLED=1` in the LaunchAgent environment and the exact phrase `run maintenance agent` here. In that mode the agent is read-only, uses bounded model/cost limits, and records its report. It does not create branches or PRs. This repo currently has no configured remote/auth combination for PR publishing.

For GitHub inbox polling, create the `sre-instruction` label in the configured repository and install/reinstall with `CLU_SRE_GITHUB_REPO=OWNER/REPO scripts/clu-sre-service install`. The watcher reads open issues carrying that label, not arbitrary issue comments.

Chat messages cannot be polled by a local daemon. Relay between-turn instructions here or into a labeled GitHub issue.
