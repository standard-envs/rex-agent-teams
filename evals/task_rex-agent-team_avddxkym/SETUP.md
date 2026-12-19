# Build a fresh trial from Git

Run [the launcher](README.md) in this folder. Authenticate Git with read access to the repositories in [sources.json](task/environment/sources.json) and the three private repositories configured in `.env`. The full Linear snapshot, attachment, reviewed opening and independent change come from a pinned private revision. Access to the public Rex checkout alone is insufficient.

1. `./start.sh --setup` installs the locked Harbor environment. It fetches missing inputs into ignored folders under `task/environment` and checks their digests or Git object inventory. If an existing file differs, move it aside before retrying. Keep private inputs, credentials and raw logs out of commits.
2. The launcher builds the native lane and application sidecar from source. Only build dependencies enter their Docker contexts. At startup the operator injects the initial state into a fresh sidecar, initializes the database and restores the conflicting PRs and tracker. The workflow map and independent update stay with the operator.
3. `./start.sh --preflight` exercises that disposable world without model calls. It advances the isolated main branch immediately for validation. The live trial uses the recorded delay. The preflight archive contains observations only.
4. `./start.sh` repeats setup using verified local inputs and Docker build cache where available, then starts the team. The hub routes model calls. The verifier consumes the exported archive after the agent phase. Check [model and judge configuration](README.md) before spending credits.

The source launcher lives in `task/runner/`. The former image archive and external operator installation are unnecessary. [The trial log](TRIAL-LOG.md) records the earlier launch attempts and repairs. The original creator gate remains historical.

## Seat identity

Launch the full lineup together. The startup service waits for one connection from each seat and closes its socket before handing each launcher its own temporary Hub credentials. Restarting a seat separately requires a fresh trial. The CLI processes share the native Rex account and workspace. Use this setup for cooperating seats. It provides no operating system isolation between mutually untrusted agents.
