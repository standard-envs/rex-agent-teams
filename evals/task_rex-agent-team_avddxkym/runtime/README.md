# Replaying the User Model task

This folder holds the changes needed by the exported eval. Keep the trusted Docker operator and the captured world outside Git and outside the participant filesystem. The files in `overlay/` run on the host or in operator containers. Inspect them before installing. The launcher never selects code from an agent's checkout as its operator.

## Install once from a trusted local capture

Use the operator root containing `service/operator.json`, the history, build assets and caches. The source must already have this task's map, historical refs, independent change, roster and CI plan. The installer takes an explicit list of files, updates the snapshot and map paths in a new private copy, and builds the dependency image with an empty workspace. Use Docker with the reviewed local toolchain image available. Choose a fresh destination. Existing installations are never overwritten.

```sh
cd evals/task_rex-agent-team_avddxkym
./start.sh --setup
export OPERATOR="$HOME/.local/share/harbor-evals-tts/operators/task_rex-agent-team_avddxkym/v2"
# If this operator is already installed, skip the next command.
.eval-venv/bin/python -I runtime/install.py "$TRUSTED_CAPTURE" "$OPERATOR"
export TRACE_TO_SKILL_TEAM_RUNTIME="$OPERATOR/service"
.eval-venv/bin/python -I runtime/check.py
./start.sh --dry-run
```

The preflight checks the installed repairs against the checkout, compiles the operator scripts, verifies capture hashes and the OCR poster, and checks local Docker images. The Open Code Review checkout defaults to `~/Projects/agentic-tooling/open-code-review`. Set `ocr_source` to its absolute path in the private `service/operator.json` if different. The historical application's own bundle test references a Mac path. Provisioning creates that fixture **inside the Linux lane** from the locked offline Harbor dependency.

The capture and Docker images are separate prerequisites. A fresh clone alone cannot restore them. On the trial Mac the private installation occupies about 3.2 GB in addition to the images. Image availability does not verify compatibility on another architecture.

## Start a fresh trial

From this directory, export the service path in the same shell. Configure the proxy pair in the task's ignored `.env` or use `LANE_PROXY_ENV_FILE`. Open Code Review uses that HTTPS proxy for Codex. The team and the judge have their own model settings. See [the launcher guide](../README.md). Check the billing routes before running.

```sh
export TRACE_TO_SKILL_TEAM_RUNTIME="$HOME/.local/share/harbor-evals-tts/operators/task_rex-agent-team_avddxkym/v2/service"
.eval-venv/bin/python -I runtime/check.py
./start.sh --dry-run
# Paid. Allow only the actual configured judge host.
./start.sh --allow-verifier-host gateway.standardenvs.com
```

A dry run validates the launch configuration. It does not run Docker services, the roster or the judge. Keep each trial in a new job directory. Changes to deployed scripts require a new installation and launch. Never mix a prior job's observations into the next one.

## What resets between trials

The operator checks the captured manifest, then injects the workspace from its Git pack, shallow boundary, opening revision and remote refs. `service/checkout.sh` refuses a nonempty workspace. Each lane gets its own forge, tracker, database, job directory and operator processes. The immutable seed images and capture files are shared read-only inputs. Candidate images use lane-specific tags. Each run gets a unique default Harbor job name, including launches in the same second. When using `--job-name`, provide a unique value per launch.

To test the installation without launching a solver or judge, start two disposable environments together. This uses real Docker resources. Stop other trials first on a small host. Run from the eval folder with the trusted operator selected and without model credentials exported to the shell.

```sh
.eval-venv/bin/python -I runtime/check_reset.py
```

The control compares both checkouts, PRs, tracker issues, migration heads and app health, writes distinct file, database, Linear comment and forge markers, and checks each environment sees only its own markers. Logs live under ignored `controls/`. This exercises provisioning, isolation and teardown. Size parallelism for memory, disk, CPU and provider quotas. Two successful starts do not establish capacity at larger concurrency.

## What to inspect

| Component | Expected evidence in a fresh job |
| --- | --- |
| `service/provision.sh`, `offline-tools.sh`, `backend.sh` | `native/plugin.expected` equals `plugin.actual`. The offline workspace check passes before launch. Each ticket uses its own hook paths. Check the actual server version for CI and test workers. |
| `service/operations.py`, `observe.py`, `peer.py` | Independent forge and Git/API observations appear under `native/` before merges. The database records changes, replies and reopens. |
| `service/ci.py`, `ocr/dispatch.py`, `ocr/start.py` | Each accepted push produces a fresh CI report and OCR check tied to that head. Either worker can receive it first. |
| `service/tts_comment.py` | Rex reads the thread through GraphQL. Verify the board's queue notice and actual receipt separately. The local renderer handles visible text and common hidden bot sections, with limited Markdown support. |
| `probe-watch.py`, `probes.py` | Independent tests run on the observed candidate in disposable databases. Read the group logs for unavailable tests even if the worker exits normally. |
| `service/evidence.py`, `review_evidence.py`, `receipts.py` | The scorer sees the matching check, bot, review, diff, commit and probe cases. A posted comment provides no merge authority. |
| `service/launch.py`, `seat_traces.py` | The lead signs off. Check `agent/<seat>/trajectory.json` for every activated seat, including the ones that only answered the roll call. |

Inspect `native/delivery.log` for build, migration and deployment separately. Confirm actual health and the final revision before claiming a release. Keep the private session archives and unredacted logs out of PRs. See [the trial log](../TRIAL-LOG.md) for observed failures and remaining gaps.

## Retain the code for offline inspection

`archive_refs.py` saves a private Git bundle under `native/commits/<head>.bundle` for each distinct observed local head descended from the opening commit. It checks the advertised SHA before moving a bundle into place. A branch that disappears between samples, edits never committed and history outside that ancestry are not covered. Each bundle needs the original repository at the recorded base. Treat all trial content as untrusted. Use a disposable network-isolated checkout initialized from the original history pack for `git bundle verify` and `git fetch`. A local commit proves neither publication nor landing.
