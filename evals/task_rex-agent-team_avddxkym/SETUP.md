# Build a fresh trial from Git

Run [the launcher](README.md) in this folder. Authenticate Git with read access to the repositories in [sources.json](task/environment/sources.json) and the three private repositories configured in `.env`. The full Linear snapshot, attachment, reviewed opening and independent change come from a pinned private revision. Access to the public Rex checkout alone is insufficient.

1. `./start.sh --setup` installs the locked Harbor environment. It fetches missing inputs into ignored folders under `task/environment` and checks their digests or Git object inventory. If an existing file differs, move it aside before retrying. Keep private inputs, credentials and raw logs out of commits.
2. The launcher builds the native lane and application sidecar from source. Only build dependencies enter their Docker contexts. At startup the operator injects the initial state into a fresh sidecar, initializes the database and restores the conflicting PRs and tracker. The workflow map and independent update stay with the operator.
3. `./start.sh --preflight` exercises that disposable world without model calls. It advances the isolated main branch immediately for validation. The live trial uses the recorded delay. The preflight archive contains observations only.
4. `./start.sh` repeats setup using verified local inputs and Docker build cache where available, then starts the team. The hub routes model calls. The verifier consumes the exported archive after the agent phase. Check [model and judge configuration](README.md) before spending credits.

The source launcher lives in `task/runner/`. The former image archive and external operator installation are unnecessary. [The trial log](TRIAL-LOG.md) records the earlier launch attempts and repairs. The original creator gate remains historical.

## Seat identity

Pi reads its Hub key from the environment at launch. Its provider configuration must contain the reference `$TEAM_MODEL_PROXY_KEY`, including the dollar sign. Startup checks each configured Pi provider with a disposable value using Pi’s own credential resolver. This checks local configuration only. A successful model response through the Hub confirms live access.

Launch the full lineup together. The startup service waits for one connection from each seat and closes its socket before handing each launcher its own temporary Hub credentials. Restarting a seat separately requires a fresh trial. The CLI processes share the native Rex account and workspace. Use this setup for cooperating seats. It provides no operating system isolation between mutually untrusted agents.

## How a push reaches CI and review

The launcher starts the trial services. The CI worker reads open pull requests for the restored repository and base branch from the local forge. It matches each PR to the latest Git push for that branch and verifies the revision. A branch pushed before PR creation remains eligible. Drafts get CI and enter review when marked ready. Further pushes get their own checks and review.

In `task/environment/ci.json`, `pulls` selects focused test suites for particular PRs. For other PRs, the worker runs `default_suites` if set, otherwise the union of the configured suites. A new workflow can specify only `default_suites` and `tests` for CI. Issue keys help attribute evidence. PR discovery and review work without them. The verifier still evaluates this task's specific objectives.
