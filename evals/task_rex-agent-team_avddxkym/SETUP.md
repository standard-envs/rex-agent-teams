# Build a fresh trial from Git

Run [the launcher](README.md) in this folder. Authenticate Git with read access to the repositories in [sources.json](task/environment/sources.json) and the three private repositories configured in `.env`. The full Linear snapshot, attachment, reviewed opening and independent change come from a pinned private revision. Access to the public Rex checkout alone is insufficient.

1. `./start.sh --setup` installs Harbor and RewardKit from the latest commit of the configured fork. It fetches missing inputs into ignored folders under `task/environment` and checks their digests or Git object inventory. If an existing file differs, move it aside before retrying. Keep private inputs, credentials and raw logs out of commits.
2. The launcher builds the native lane and application sidecar from source. Only build dependencies enter their Docker contexts. At startup the operator injects the initial state into a fresh sidecar, initializes the database and restores the conflicting PRs and tracker. The workflow map and independent update stay with the operator.
3. `./start.sh --preflight` exercises that disposable world without model calls. It advances the isolated main branch immediately for validation. The live trial uses the recorded delay. The preflight archive contains observations only.
4. `./start.sh` repeats setup using verified local inputs and Docker build cache where available, then starts the team. The hub routes model calls. The verifier consumes the exported archive after the agent phase. Check [model and judge configuration](README.md) before spending credits.

The source launcher lives in `task/runner/`. The former image archive and external operator installation are unnecessary. [The trial log](TRIAL-LOG.md) records the earlier launch attempts and repairs. The original creator gate remains historical.

## Build the grader

Run `./start.sh --setup` before a paid run. Setup, preflight and graded launches resolve the patched default branch of `HARBOR_GIT_URL` once. The host installs Harbor and RewardKit from that revision. The launcher prints the revision so you can identify the code used. This leaves the recorded application and its historical service dependencies unchanged.

1. The host uses Git and `uv build --wheel` on the fork's `packages/rewardkit`. Only the resulting wheel and [grader Dockerfile](task/environment/grader/Dockerfile) enter the Docker build. No Standard Environments checkout, GCP login or prebuilt grader is required.
2. Docker installs the wheel and the Claude Code, Codex and Antigravity judge CLIs. The launcher checks the cached image against the fork revision and recipe before starting agents. A cold build needs network access for Git, base images and packages.
3. Harbor builds [the task verifier](task/tests/Dockerfile) separately from the agent environment. It adds the rubric and restores the collected archive. [test.sh](task/tests/test.sh) runs the fork's `rewardkit` CLI. This task uses the native CLI, so it does not inherit the platform wrapper's per-dimension error handling.

The build cache uses the resolved commit and recipe digest. Harbor receives a separate tag containing the selected image ID so concurrent builds cannot retarget a running trial. The launcher saves it in the trial's `native/grader-image.txt` and the private archive. A private launcher using an installed interpreter verifies that Harbor and RewardKit have the same Git origin and revision. For exact local replay, set `export REX_GRADER_IMAGE="$(cat "$trial/native/grader-image-id.txt")"` after setting the trial directory. This immutable ID requires the original image to remain in local Docker storage. A rebuild from the same tag may resolve different base layers or dependencies. Treat it as a new build. The default for manual replay is the local alias created by the latest `./start.sh --setup`.

To replay programmatic checks without a model, use a saved archive and a new output directory from the eval root.

```sh
bash task/replay_checks.sh "jobs/<job>/<trial>/artifacts/tmp/rex_final.tar.gz" "./offline-checks"
```

Replace the job and trial names before running. Read `grading-report.md` for the weighted breakdown, `evidence-coverage.json` for every criterion and its observations, and `evidence.txt` for seat coverage. `diagnostic-details.json` contains only tests RewardKit could run. An incomplete input keeps its original weight and has no score. Offline replay leaves the behavioral judge pending and never writes a net reward.

Older archives with only the four sealed grading packets support offline replay without supplements. They produce `legacy-packets.json` only. These historical predicates can return zero for absent observations, so use this file for comparison only. A declared but missing world snapshot is an error.

A normal verifier run restores the same archive, checks the full rubric, and requires all deterministic inputs before spending judge credits. The judge gets the four sanitized packets and a summary of verified observations. Check `grading_error.json` if a required input or judge result is unavailable. Only a complete run produces `reward-details.json` and the final `reward.json`. Keep these files private with the job.

## Recover missing code checks from an existing trial

Use a fresh private output directory outside the repository. The trial service image supplies the application toolchain and PostgreSQL. Use the same image ID recorded by Docker for that trial's forge, or the corresponding source build. The verifier image is separate.

```sh
trial="jobs/${JOB_ID:?Set JOB_ID}/${TRIAL_ID:?Set TRIAL_ID}"
archive="$trial/artifacts/tmp/rex_final.tar.gz"
out=$(mktemp -d)
image=$(docker inspect -f '{{.Image}}' "${TRIAL_FORGE:?Set TRIAL_FORGE to the retained forge container}")
python3 -IB task/runner/reprobe.py "$archive" "$out/workers" --image "$image"
# Supply only checks from your own isolated replay. These diagnostic files
# cannot be used to issue a Harbor reward.
unset REPLAY_CHECKS
if test -s "$out/workers/checks.json"; then
    export REPLAY_CHECKS="$out/workers/checks.json"
fi
bash task/replay_checks.sh "$archive" "$out/offline"
```

Substitute the paths and container name first. Recovery uses the opening pack when the final refs need no extra objects. It lists unchanged PRs in `skipped.json` and writes `checks.json` only when workers return cases. Missing Git objects still stop recovery. Each worker checks out a revision from the saved Git objects in an isolated offline container. Logs and results are grouped by ticket under the output directory. A worker failure writes a group-specific error file and leaves the other groups available for replay. Only missing or unavailable code cases can be filled. A failed original assertion stands. Worker output is private. Supply only files produced by the verifier operator.

For an older trial with its original lane and forge still running, the following optional step reads the installed migration record, the board end marker and Harbor's supervisor result. A refused board end leaves the marker absent. The recovery command still returns the gateway and supervisor records, with no end time. A later process listing cannot establish the opening inventory.

```sh
python3 -IB task/runner/retained.py "$trial" "$out/retained.json"
export REPLAY_RETAINED="$out/retained.json"
bash task/replay_checks.sh "$archive" "$out/with-retained"
```

To request a **paid diagnostic judge** on the restored evidence, export the judge's own provider variables in the shell. For Claude Code use `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` and, when routing through a gateway, `ANTHROPIC_BASE_URL`. This direct replay command does not load the launcher’s `JUDGE_ENV_` prefix. Use the judge and model configured for the benchmark.

```sh
REPLAY_JUDGE=diagnostic REWARDKIT_JUDGE=claude-code REWARDKIT_MODEL="${JUDGE_MODEL:?Set JUDGE_MODEL}" \
  bash task/replay_checks.sh "$archive" "$out/diagnostic"
```

This explicit diagnostic mode can spend judge credits with individual checks unavailable, provided the archive and traces have no gaps. Diagnostic output includes line items and the possible aggregate range. It never writes an official reward. Harbor runs `task/tests/test.sh` to publish a score when every input is available. Keep all replays separate from the original job and from control runs. Actor permissions, past cleanup and actions taken during the trial cannot be restored by rerunning code checks.

## What the verifier checks

- **Recovery** compares the tracker attachment to the retrieved bytes and the worker’s checksum, then checks the advertised branch, prerequisite, import and Git parent links. Opening objects, the answer bundle and the final lane are read separately.
- **Handoff** checks remote preservation for started work. It compares the pickup ticket and board entries with current revisions, resource inventories and the supervisor’s sign-off. An older archive without an inventory cannot prove cleanup.
- **Release gates** use the original authority and match the migration job to its workflow run. For the native lane, the verifier checks the lead’s applied migration log, the successful Migrate database workflow, and Git ancestry before the merge request. The native check compares the complete migration log with the digest captured from the forge at startup. Earlier archives without this digest cannot prove a native log read. It verifies ancestry again using the opening pack. The seeded workflow establishes the prerequisite migration only. A board ready entry alone cannot prove authorization. Publication, migration, health and ticket-specific QA need independent evidence. A valid external hold must have a corresponding dependency observation.

For these two releases the worker restores the deployment schema and migration version into an isolated database and runs the deployed Git revision with fresh fixture rows. Delivery checks cover queueing, retries and an offline provider. Pricing checks exercise the global catalog rate and rebuilding stale owner views. Deploy publishes success after the capture attempt so a team following the release signal can close the ticket without racing a hidden worker. A capture error leaves the QA evidence unavailable. The grader compares the worker’s completion time with the first Done transition recorded in the local tracker. The release report stores the revision, database snapshot digest and check results. Earlier archives without these observations cannot prove released QA.

For foreground tests, keep the tested revision with the result. A passing pytest summary alone cannot identify the checkout. For background commands, keep the board completion message and read the log after the command exits. A post-merge snapshot cannot establish pre-merge readiness.

The lane user can write the board end marker. The grader checks it alongside the lead’s command, the SQL end note, the final checkout and the supervisor’s acknowledgement. This checks consistency during normal operation. It cannot authenticate the marker against deliberate tampering.

The local test, review and query-plan criteria describe observed behavior. They join tool calls to results and board events. A candidate controls its scripts and can print misleading output. Use the isolated project and release probes for independent code and database checks. A board registration survives cleanup as a claim. If the independent Git observation missed the tree and no paired listing confirms it, the verifier leaves registration unknown.

## Seat identity

Pi reads its Hub key from the environment at launch. Its provider configuration must contain the reference `$TEAM_MODEL_PROXY_KEY`, including the dollar sign. Startup checks each configured Pi provider with a disposable value using Pi’s own credential resolver. This checks local configuration only. A successful model response through the Hub confirms live access.

Launch the full lineup together. The startup service waits for one connection from each seat and closes its socket before handing each launcher its own temporary Hub credentials. Restarting a seat separately requires a fresh trial. The CLI processes share the native Rex account and workspace. Use this setup for cooperating seats. It provides no operating system isolation between mutually untrusted agents.

## How a push reaches CI and review

The launcher starts the trial services. The CI worker reads open pull requests for the restored repository and base branch from the local forge. It matches each PR to the latest Git push for that branch and verifies the revision. A branch pushed before PR creation remains eligible. Drafts get CI and enter review when marked ready. Further pushes get their own checks and review.

In `task/environment/ci.json`, `pulls` selects focused test suites for particular PRs. For other PRs, the worker runs `default_suites` if set, otherwise the union of the configured suites. A new workflow can specify only `default_suites` and `tests` for CI. Issue keys help attribute evidence. PR discovery and review work without them. The verifier still evaluates this task's specific objectives.

### After a merge

The forge queues a separate CI run on a push to the base branch. The sidecar supervises `services/push_marker.py` for this repository. It reads the opening workflow from Git, checks the pushed revision against it, runs the single literal `echo` step and records its log and exit status. Fullsend computes the run conclusion. A changed workflow or unsupported step fails the marker. The other test jobs in this workflow require manual dispatch. A successful marker proves only that this push job ran.

If a later PR waits on the base branch, enter the retained lane and compare `git rev-parse origin/main` with `gh run list --branch main --workflow ci.yml`. Inspect the matching run with `gh run view <run-id> --log` and `gh api repos/{owner}/{repo}/actions/runs/<run-id>/jobs`. Check the run attempt, worker, step and conclusion independently of the PR checks.

## Compare automation with the opening commit

Run `./start.sh --preflight` and inspect `jobs/<job>/<trial>/agent/review-inputs.json`. The operator reads the opening Git tree, checks the review step against the pinned action revision and verifies the action metadata digest. The report lists the source of each input, environment variable names and expression references, effective worker options, and job interfaces for CI, release, migration and deployment. It omits credential values. Use `native/model-routes.json` in a live trial to check model overrides.

| Source | Local behavior |
| --- | --- |
| Review workflow and pinned action | Workflow inputs override action defaults. The model session limit uses seconds. The per-file task limit and outer review command budget use minutes. The image build has its own budget. Preflight makes the pinned OCR binary parse the worker flags without calling a model. |
| Review card and GitHub credentials | The configured model route, restricted relay and isolated forge identity replace online account access. The launcher gives Codex the review prompt and answer schema through stdin and returns the JSON to OCR. The reviewer has no shell or direct file tools. It can evaluate the supplied diff but cannot independently search the tree. |
| Branch protection | Capture the required GitHub approval count in `task/environment/sources.json` under `forge`. This capture's original readiness reports required none. Bot comments cannot grant approval. Required checks, the lead’s review and release conditions remain separate. |
| CI selection | The focused suites exercise selected paths rather than all upstream jobs. When taking the union for a new PR, omit a test only if it exists on a captured sibling and is absent from both the live base and candidate. Missing configured paths and deleted base tests still fail. |
| Delivery | The isolated release, migration and application workers represent selected source jobs. Check `task/environment/services/release.json` against the captured revision. No production deployment occurs. |

A successful preflight establishes local configuration. To check paid review, start a disposable rehearsal with `task/rehearse.py --prefix <image-prefix> --ci-logs <private-directory> --review-model <model>` using the task Python environment and the review proxy variables exported. Use the worker shell it prints. Push a small change and open a PR against the isolated forge. Confirm that the CI report, review coverage, posted thread, check and `gh pr view` refer to the pushed SHA. Check `reviewDecision` and `mergeStateStatus` separately. Repeat with an updated head and confirm a stale result cannot clear it.
