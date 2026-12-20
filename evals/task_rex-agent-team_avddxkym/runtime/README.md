# Replaying the User Model task

For current launches use [the source setup](../SETUP.md). The installation instructions below apply only to earlier captures that used an image archive. Keep the trusted Docker operator and the captured world outside Git and outside the participant filesystem. The files in `overlay/` run on the host or in operator containers. Inspect them before installing. The launcher never selects code from an agent's checkout as its operator.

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

## Offline replay and job export

The operator copies per-seat ATIF, activity, board and hub records, commit bundles, CI reports, review logs and deployment observations into the hub before the collect hook. The hook packs those supporting files and four sealed scoring packets into `/tmp/rex_final.tar.gz`. Harbor carries that single file to a separate verifier. The verifier restores the scoring packets to `/logs/artifacts` and retains supporting data under `/tmp/rex-evidence`. The current judge still gets only its declared files. A message in the archive does not prove a recipient read it.

Use the operator version matching this checkout. Run `runtime/check.py` before a live launch. The archive layout changed from four declared files to one tar. For an older completed job with all four files and the corresponding operator export, the exporter can construct the new archive without editing the job.

From this eval directory, replace the trial path and use a new output directory for each export.

```sh
trial=jobs/2026-12-19__09-01-03/task__LK4ACdG
out=controls/archives/$(basename "$trial")
.eval-venv/bin/python -I runtime/package_job.py "$trial" "$out"
./runtime/replay_checks.sh "$out/rex_final.tar.gz" "$out/checks"
```

The ZIP contains the entire local job including judge logs, launch metadata and original scores. For legacy jobs it also holds the reconstructed tar separately under `replay/`. It can contain sensitive data. Keep both archives local and outside Git. Only the tar goes into the grader. Raw CLI session archives, credentials files, previous verdicts and judge outputs stay outside that tar. Treat traces as private even after redaction.

Replay uses the local verifier with networking off. Open `grading-report.md` for measured points, unavailable criteria and evidence. The machine-readable files are `evidence-coverage.json` and `diagnostic-details.json`. Offline replay skips the judge and never produces a net reward. It leaves the original job unchanged.
