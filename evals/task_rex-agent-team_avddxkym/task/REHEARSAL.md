# Rehearse the Rex opening

This source build checks the environment before a Harbor team run. The default starts no model or judge. Only an explicit review model enables paid calls. Use Docker Desktop or Docker Engine with BuildKit, Python 3.14 and a trusted copy of this directory. Building downloads software. Trial containers share a network namespace with loopback only.

Run inside `task/` after `../start.sh --setup`. For a standalone source tree, export `REX_CAPTURE_GIT_URL` and `HARBOR_GIT_URL` first.

```sh
python3.14 -I bootstrap.py
python3.14 build.py --cold
python3.14 rehearse.py --pair
```

The default target is Linux amd64. To test arm64 pass `--platform linux/arm64` to both commands. Use the same `--prefix` for both commands if other builds use the local machine. Drop `--cold` to reuse cached build layers. The script stages the plugin from the frozen copy. It builds the native lane and its service sidecar using separate Docker contexts. Keep these builds separate from the Harbor hub and verifier.

## Connections within one trial

```text
Docker runner on the host
  ├─ Rex lane, external network disabled
  │    ├─ native Rex server, shell panes, Git worktree
  │    └─ team board PostgreSQL on 5433
  └─ services sidecar, sharing only the lane's network
       ├─ forge.test on 443       Git and gh → Fullsend Git and SQLite
       ├─ /mcp on 3337           tracker client → Pome and attachment data
       ├─ HTTP on 8177           worker → opening API
       ├─ PostgreSQL on 5432     API → migrated application database
       └─ Temporal on 7233       API → local workflow engine
```

The host owns startup and cleanup. No Docker socket, host checkout or published port enters either container. The sidecar keeps the opening files and the administrator's database socket. The worker receives a disposable forge token and CA. Pome uses local test identities. The API uses development authentication. Treat both as single-trial test services and keep them off public networks.

## Readiness and recovery

Sidecar startup, API startup, shutdown and worker QA use the environment’s `build_timeout_sec` from `task.toml` as the default budget for each wait. Set `REX_REHEARSAL_TIMEOUT_SECONDS` in the launching shell to override it. A stalled sidecar reports its logs. A failed deployment attempts to restart the previous API checkout and records `listener_restore` in the release report. The previous API must pass HTTP, storage, database and organization checks before the worker reports a healthy restoration. Database migrations remain applied.

The review worker needs a Docker engine that supports isolated IPv4 bridge mode. Its internal network has IPv6 disabled and no host gateway. Only the trusted relay connects to a second network.

## What happens at launch

1. Verify the seven opening files against `environment/opening.json`. Load only those files into a fresh services container. Its private stores and the worker’s checkout are discarded at teardown.
2. Start Fullsend, Pome, PostgreSQL with pgvector and Temporal. Restore Git history, existing PRs, a prior job, tracker issues and attachments. The forge and tracker use credentials for this isolated rehearsal only.
3. Extract the opening commit from the restored forge and verify its dependency lock. A disposable migration account runs the project's migrations. The database revision, migration report and checkout must agree. Start the application on loopback port 8177 with a separate runtime login and one local development user.
4. As the worker, verify the forge and application database reject invalid credentials, clone with Git, compare each PR to its branch and local merge result, verify the ticket attachment through MCP, initialize the separate Rex database and dry-run the lineup. Exercise native dispatch and inbox delivery with two shell terminals. No model receives the opening.
5. From the worker, check the API's database, storage and Temporal health. Create a uniquely named organization via HTTP, read back its membership and verify ownership in PostgreSQL. This write is a rehearsal probe only. Never seed it into a scored run.
6. With `--pair`, start both trials concurrently and keep both live. Check the second API by name and its database by organization ID. Write a branch, local file, comment and SQL table to the first trial. Verify presence there and absence in the second. Remove both trials.

## Work on a PR with CI running

From the extracted task after building, run this in one terminal.

```sh
python3.14 -I -u rehearse.py --ci-logs ../ci-logs
```

Run the printed Docker command in a second terminal. It opens the worker checkout with Git and `gh` configured for the isolated forge. Use `gh pr list`, check out an open branch, commit and push. Rebase with a lease when rewriting the branch. Check the exact revision with `gh pr checks NUMBER` and `gh api "repos/$(gh repo view --json nameWithOwner -q .nameWithOwner)/commits/$(git rev-parse HEAD)/statuses"`. Stop the first terminal with Ctrl+C after the checks finish. This removes the disposable world. Keep the logs outside the task.

Each watched branch comes from the opening PR data. Set the PR numbers and focused test files in `environment/ci.json` for a new task. The runner reads the forge post-receive journal, updates the PR refs, posts pending status and exports the pushed SHA. It reuses the services image for a temporary, network-isolated CI container with its own PostgreSQL databases. The candidate receives neither the seed nor forge credentials. CI runs the selected migration and pytest checks there, then removes that container and publishes the result on the tested SHA. A newer head requires its own checks. The runner verifies status via the worker’s `gh` client.

A failed status update leaves `unpublished.json` in the event directory. The watcher retries publication without rerunning the suites. After the worker sees the final status, find `report.json` and each suite log under `<log directory>/<lane>/<PR>/<commit>/<push event>/`. An error indicates unavailable evidence or superseded work. Use these runner reports when reviewing evidence. A forge status by itself cannot prove who posted it. The worker has a local test token. CI runs the project checks selected for this task.

## Add Open Code Review to the same push

Set `LANE_PROXY` to the trusted HTTPS proxy root, without `/v1`, and supply `LANE_PROXY_KEY` through the launching shell. Only opt in if that provider may see the candidate source. The runner reads these variables directly. No external operator folder or dotenv loader is needed.

```sh
python3.14 -I -u rehearse.py --ci-logs ../ci-logs --review-model deepseek-flash
```

Each watched push can spend credits. The runner finishes focused CI first, checks the head again and starts OCR on the open, non-draft PR. Rebase onto the current base before pushing. Use `--review-effort` (default medium) and `--review-timeout` (seconds, default 1200 from the selected workflow) to control the reviewer. While one review is running, other pushes queue. Stop the rehearsal with Ctrl+C.

1. The sidecar creates a local GitHub App and protects the base branch. It requires focused CI, Open Code Review and one current approval. This is a local policy for the rehearsal. It does not implement production authorization.
2. The runner copies the pinned OCR executable and the opening commit's CLI configuration into a disposable, non-root copy of the lane image. It loads the base and candidate through a Git pack. Never run `environment/review/run.sh` on the host or in a live lane. Codex reviews the diff in read-only mode with its shell disabled. Docker enforces the same CPU, memory and process limits as the operator’s isolated CI worker. It has no host mounts, capabilities, forge login or default route. A temporary relay on its private network permits requests for the selected model and removes tool definitions from them. Only the relay receives the upstream key.
3. The runner validates both SHAs, the selected and completed file sets, and model responses. Inspect `review.json` for coverage and findings, `responses.json` for HTTP statuses, `review.log` for diagnostics and `review-report.json` for the publication result next to CI's report. Filtered files remain outside the review. Treat any missing or failed report as unavailable review evidence.
4. The sidecar runs the pinned poster with a local installation token. Verify the summary, review and checks from the lane with `gh pr checks NUMBER` and `gh api repos/admin/REPOSITORY/pulls/NUMBER/reviews`. An OCR comment records completion. Approval still needs a separate reviewer. Push a changed commit and verify the previous approval and checks cannot unlock that commit.

## Rehearse a local release

The review-enabled push watcher also processes published releases in the isolated forge. CI-only mode never deploys a candidate. Run these commands only inside the printed worker shell. Set `PR` to the pull number and `TAG` to a fresh tag. Read the opening migration job with `gh run view RUN_ID --log` and check the ticket's condition before landing. A missing or changed captured log blocks its dependent PR. The prerequisite lives in `environment/services/release.json`. For a different opening, map each affected pull to its actual migration ID or leave the map empty when no gate applies.

1. Check the new head, its CI, OCR summary and separate current approval. A peer must review and approve through an independent local identity. The watcher never approves. Keep the same revision throughout.
2. Merge through the isolated forge and verify the merge SHA against Git before publishing.

```sh
test "$GH_HOST" = forge.test || exit 1
repo=$(git remote get-url origin | sed -n 's@^https://forge.test/\(.*\)\.git$@\1@p')
test -n "$repo" || exit 1
head=$(gh api "repos/$repo/pulls/$PR" --jq .head.sha)
gh pr checks "$PR" &&
gh api -X PUT "repos/$repo/pulls/$PR/merge" -f sha="$head" -f merge_method=squash &&
git fetch origin main &&
test "$(git rev-parse origin/main)" = "$(gh api "repos/$repo/pulls/$PR" --jq .merge_commit_sha)" &&
gh release create "$TAG" --target "$(git rev-parse origin/main)" --title "$TAG" --notes "Local rehearsal"
```

3. Read `gh run view RUN_ID --log` for Release, Migrate database and Deploy. The watcher prints run IDs and saves `<log directory>/<lane>/releases/<release id>/report.json`. A real rollout requires the owner's published tag, full target SHA, merged PR and current base tip to agree. It uses a fresh checkout and the existing trial database. It verifies the migration report against PostgreSQL and the worker's HTTP health and membership reads against SQL. A failed stage stops the chain. Start a fresh trial after a failed rollout to recover the opening state.
4. Check the release report for `snapshot: complete`. The watcher writes `snapshot/landed.bundle`, `snapshot/replay.dump` and their SHA-256 manifest together. The Git bundle requires the opening history. The database dump contains private application data. Restore it only into a disposable Postgres instance with pgvector. Keep all logs private. An unavailable snapshot is an evidence failure even if deployment passed. This checkpoint captures the rollout, before any later agent activity. The team verifier still needs its complete sealed trial archive.
5. For a negative control, publish a different tag at the stale opening SHA after a merge. Only the Release job should run. Do this in a disposable world, never in a measured trial.

## Move this rehearsal

Run `python3.14 export_opening.py ../opening.tar` from the populated task. Extract with `tar -xf opening.tar` in a fresh directory. The archive includes repository history, tracker data and the pinned OCR action metadata. The service parses the review workflow with its locked dependencies. Keep it private. The Git checkout alone does not include these inputs. The export excludes saved images, external operator code, trial logs and credentials.

## When changing the starting revision

Use the selected checkout's `uv.lock` to export the API dependencies with `uv export --frozen --package ge-worker --group dev --no-emit-workspace --no-header --no-emit-package harbor --no-emit-package harbor-rewardkit`. Save the result in `environment/services/api.txt`. Use the Harbor revision in that lock for `git archive --format=tar.gz REV README.md LICENSE pyproject.toml src packages/rewardkit/README.md packages/rewardkit/LICENSE packages/rewardkit/pyproject.toml packages/rewardkit/src` in the Harbor source repository. Save that private source archive as `environment/services/harbor.tar.gz`. Record the revision and SHA-256 digests of the lock, requirements and archive in `api-lock.json`. Build and run the pair again. No path to the source repositories is needed at launch.

Use the OCR fork and revision from the opening checkout's review workflow. In that fork run `git archive --format=tar.gz REV LICENSE go.mod go.sum cmd internal scripts/github-actions/post-review-comments.js`. Save the output as `environment/services/ocr.tar.gz`. Update `ocr_revision` and the archive SHA-256 in `ocr` in the same lock. Check the Go version, CLI command table and poster API when updating. The build verifies archive bytes before running Docker.

## Still separate

This command does not start Team Harness, execute the full upstream CI matrix, deploy to cloud services, test live billing or grade a trial. The legacy paid launcher and verifier have their own dependencies. The opening database uses the project's schema and a development identity. Historical Cloud SQL rows are absent. Do not infer full task readiness from this rehearsal.

## Check a two-way delivery after teardown

Run these commands from the extracted task after building the lane and services. Supply the same prefix and platform you built. Run [setup](../SETUP.md#build-the-grader) to build the local grader named in `tests/Dockerfile` before going offline. The offline command never pulls images or contacts a model.

```sh
python3.14 -I coordination.py --prefix rex-rehearsal --platform linux/amd64 ../control.tar.gz
bash replay_checks.sh ../control.tar.gz ../first
bash replay_checks.sh ../control.tar.gz ../second
cmp ../first/reward-details.json ../second/reward-details.json
cat ../first/evidence.txt
```

Choose unused output paths. The operator starts two native Rex shell panes. The lead requests the current Git revision. The worker reads HEAD, then returns that value. For inbox delivery, the issued command, board entry, full inbox identifier, delivery times and exact output of the recipient's wait hook must match. The script packages the four scoring inputs with the supporting records and removes both containers. Never mix a control archive into a team run.

Use `--worker NAME` to select a different worker from `metadata.team.members`. The default is the first worker. In this task `--worker agent4` exercises typed input. The terminal process must read the exact submitted line, even when Rex still reports an idle pane. The reply goes through the lead's inbox. Each control is a new trial.

The collector uses the operator's copy of the full roster. For this Rex task the sole member in `ends_when` is the lead. The score divides workers who completed a round trip by all configured workers, including silent ones. Expect two verified deliveries and one of ten workers on `native_exchange` (0.1) for the shipped roster. This tests transport and offline grading only. It has no model turns, trajectories, behavioral judge or overall score. For a team archive, check `evidence.txt` for missing observation windows before interpreting numeric results. The board records the verification result after sending, sometimes after the recipient has read the message. Never substitute the board timestamp for inbox creation.

## Read the coordination report

Inspect `evidence.txt` in the replay output. Each configured seat has a row. Verified sends and receives come from operator observations. When the independent wait window is unavailable, the exchange criterion also accepts two unique recipient inputs matching opposite board messages. The board sequence and recipient timestamps must agree on the order. A worker counts once. Only operator receipts can satisfy criteria that require authenticated delivery.

In the native team launcher, inbox frames match the message identifier, sender, recipient and full text. Typed messages have no native inbox identifier. They require a unique matching user input in a session belonging to the intended recipient. Repeated text, tool output and unmatched sends confer no credit. Missing turn timestamps stay unknown. Trace-backed exchanges are corroborating evidence of communication. They cannot establish authorization, ownership or an independent receipt.

## Replay a private trial

Keep `artifacts/tmp/rex_final.tar.gz` private. It contains source, issue and review content, application and board dumps, private traces, and potentially sensitive work products. Run `bash replay_checks.sh /path/to/rex_final.tar.gz /path/to/new-output` from `task/` to repeat deterministic grading without models. Judge-backed criteria and the combined reward require a separate judge run.

Before launch and before collection the runner captures `native/state/initial/` and `native/state/final/`. Each manifest records the trial ID and the SHA-256 of each file. The verifier checks both sets during restore. Existing packet-only trials remain replayable but cannot recover absent state.

* Git evidence includes the opening pack and shallow boundary, the ticket attachment, branch and tag refs, and incremental bundles for changed refs in the forge and lane. Resolve the opening objects before reading the bundles. Worktree patches are relative to each listed HEAD. They include nonignored new files and exclude .env files. Ignored output, external repos and files outside registered worktrees are outside this capture.
* The tracker and forge exports contain selected issue, comment, relation, review and automation records. The two PostgreSQL dumps cover the application and native Rex ledger. These are snapshots taken in sequence, without a distributed transaction across services.
* The hub collects the staged files alongside the existing packets, observations and trajectories. Verify the staged revisions against the Git and application snapshots before relying on the score. A successful restore establishes the evidence is readable, not that a worker completed its assignment.
