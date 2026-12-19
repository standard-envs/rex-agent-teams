# Installation status

[The trial log](TRIAL-LOG.md) records the local integration work after export. The creator stopped before emitting a complete task. The original `gate.json` records that result. A subsequent Harbor run does not retroactively pass the creator gate or supply a reference solution.

Use [the launch instructions](README.md) from a trusted checkout. The launcher stages the frozen plugin for Team Harness under `task/team/plugins/`. It refuses to overwrite a different copy. Keep `.env`, the operator runtime, initial data and jobs private.

The operator needs the matching workflow map, base checkout and independent change, ticket and attachment snapshot, PR refs, review tooling and offline dependencies. It must start a fresh isolated forge and tracker, restore the application database, launch CI and review workers, and connect release and QA services. It must verify the installed plugin against the export before starting the native Rex lane. A successful dry run checks none of these service interactions.

For this trial the four Claude Code seats use DeepSeek Flash. The remaining seats keep their recorded models. The operator uses a shared model proxy. The separate verifier uses a Claude Haiku API route. Confirm both accounts before spending credits.
