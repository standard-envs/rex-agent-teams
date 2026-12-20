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

To replay programmatic checks without a model, use a saved archive and a new output directory from the eval root.

```sh
bash task/replay_checks.sh "jobs/<job>/<trial>/artifacts/tmp/rex_final.tar.gz" "./offline-checks"
```

Replace the job and trial names before running. Read `evidence.txt`, `reward-details.json` and `reward.json` in that directory. This omits judge criteria and their dependent aggregate. A successful replay confirms that the grader could process the evidence. Check the evidence report for missing observations.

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
