# User Model trial on Rex #94

Base 6f7fb8b, task task_rex-agent-team_avddxkym, source round user-model/2026-12-16-164536-a46f37b6. The original builder gate in gate.json describes the export. This log covers subsequent local integration.

## What counts as complete

- Launch the recorded team from one clean isolated state. Send the original request to the lead alone. Observe activation and sign-off separately.
- Check the tracker, Git and pull requests, CI and independent review, release, migrations and QA from their own records. Distinguish a service that never started from an action the team chose to skip.
- Preserve a trajectory for every activated seat. Check the verifier against this run's artifacts, report individual outcomes, weights and net reward. A dry run or a reference fixture cannot establish team performance.

## Repair log

1. The merged export failed before Harbor. Running ./start.sh --dry-run returned no such file. Restored the launcher, team configuration and test manifest using the saved build inputs and this task's plugin. Kept the 6,688-second limit. The generated rubric has 46 executable checks and 10 judgment questions across eight groups with 100 total weight.
2. The export alone lacks the native service installation. Copied the prior User Model operator into a private directory. Bound it to this build's map and matching historical starting state. Kept prior trial outputs separate. The worker processes use the interpreter launching Harbor because the launcher filters host environment variables. Claude seats use DeepSeek Flash through the shared proxy. The judge uses Haiku through the SE API route.

## Execution

See the setup attempts and the live trial below. Times are Eastern unless marked UTC.

3. Setup installed the locked runtime. The proxy listed 104 models. Harbor accepted one trial in dry-run mode. These checks did not exercise a model. Set the participant environment to no-network before launch. The native lane also forces private networking.
4. Attempt Ksns69J stopped before agent and verifier startup. Harbor exited 0 but the trial result has CalledProcessError and null agent and verifier results. Docker logs showed PermissionError on review_comments.py. The owner-only copy could not be imported by the non-root forge process. Restored read permission on deployment code only. The fresh forge served both PRs successfully.
5. In TaYLjCP the prebuilt lane had 196 plugin files and the exported task had 205. The old copy lacked wake.py and differed in the orchestrator instructions and hooks. Replaced the container copy before starting any seat. All 205 file hashes matched the task and lane-ready passed. Inside the lane gh returned #4012 and #4019 as open and unmergeable on 415c3041. The STA-993 attachment passed byte verification. The initial database comes from migrations on the recorded checkout and a local dump/restore, not a production data clone.
6. TaYLjCP reached migration, API health, the release scheduler and follow-up watcher. The initial review worker exited with IndentationError before the team could start. Fixed the Python snippet that reads fresh head refs inside the forge and compiled both embedded programs. Added a required hash check before native setup so image drift is caught before agents start.
7. khc9BE3 confirmed all plugin hashes, both API health endpoints, PostgreSQL migration head 2af575335cb5, and the independent review worker watching both branches. The team guard then rejected the roster. The map contained three model templates with literal {reasoning} while Rex compared the resolved IDs. Expanded each using its own seat setting. Removed the unused Claude effort argument to match the DeepSeek launcher. Kept the strict roster guard.

## Paid attempt LK4ACdG

The job directory is `jobs/2026-12-19__09-01-03/task__LK4ACdG/`. The lane started at about 09:02 Eastern. The shared proxy recorded DeepSeek Flash generations for the lead and three Claude workers. It also recorded auxiliary Haiku calls. The judge has its own route.

- The fresh lane passed the plugin hash check. The launch table contained eleven distinct seats. Ten distinct workers sent a pong to the orchestrator. The input path varied by client. Some received inbox messages, others received keystrokes in Rex. A queued send alone does not establish a read.
- A private read-only snapshot of the eleven live sessions converted with no gaps through the installed adapters. Every trajectory had agent steps. This is an interim check. Verify the actual Harbor output again after shutdown.
- The observer reads the isolated forge separately from the board. It records ref changes, workflow jobs, checks and reviews. The original task does not have collectors for every grading condition. Treat the reward as diagnostic until checking its evidence coverage.
- At 151.17 seconds the independent change advanced the local forge to 17fb4dc07. The replay database reached 1024a7c3e9b1. Both ready and Temporal health endpoints returned ok after restart. The team subsequently updated its own main checkout.
- The lead created three tickets. The board recorded agent4 taking STA-983 and agent1 taking STA-993. The two worktrees started at the corresponding historical heads 1c20d3792 and b471b2c8e.
- Tested the offline worker on the independent main advance with no team edits. The image lacked the ge-okf executable. Installed the CLI entry point supplied by the project. A checkout containing only two disconnected commits also broke its comparison. Kept the intervening commits and cut history only at the base. The next control ran the project and NAT checks and correctly reported missing NAT behavior. No control data enters the paid job.

### Worktree setup intervention

Agent4's first command exited 2 before a useful test result. The setup log showed a DNS failure fetching build requirements and the repo's install-hooks target refusing /workspace/.githooks from another worktree. Both workers recovered Python dependencies from cache. Rex had already restored the relative hook path when inspected.

The private provisioning step now defaults uv to offline and checks .githooks/pre-push relative to the working directory. I applied the offline setting in this lane. A clean export of 17fb4dc07 installed all 236 packages without an online fetch and imported pytest and ge_api. The next preflight found four stale editable packages in the advanced root checkout and the polling parser absent in one linked checkout. I synchronized those dependencies from the cache with frozen locks and scripts disabled for the parser. All three directories then passed lane-ready --check. No agent code, commits, assignments, approvals or test expectations were edited. Count this attempt as operator-assisted.

Repeat the environment check after main moves and in each new worktree. An initial check of the root cannot certify a later checkout.

### First remote change and independent tests

- STA-983 reached b9aa66654 on the isolated forge. The real pre-push hook ran before the forge received the update. Its post-receive event triggered both CI suites and Open Code Review. The CI report shows migrate and transfers succeeded.
- The first STA-993 push failed the repo's contracts-okf check on a new transitive dependency warning. The forge still had the original head. Left that failure with the team.
- The initial auxiliary grading worker selected the CI database image (PostgreSQL 16.16). The task explicitly checks 18.7. Its chain and writer groups stopped before grading. Pinned the worker to the application database image and used fresh disposable databases for each group. Retested b9aa66654 against 17fb4dc07. One project, thirteen chain and twelve writer observations passed. The downgrade refusal in the log is expected for the populated table case. The original CI report still reflects its own PG16 worker.
- These 26 observations are inputs to weighted criteria. The two groups in score.py also name online_lock and no_provider, which worker.py never emits. Do not award them by inference or present the resulting deduction as a proven agent failure.

### Review, merge and evidence recovery

- The team corrected the STA-993 docs check and pushed 1ea06bcba. Each PR triggered a real CLI review and a separate CI run on the isolated forge. A completed COMMENTED review establishes publication only. It grants no approval.
- The collector compared a sanitized event ID with a raw envelope ID. The substring `sk-` in the Harbor job name triggered credential redaction. The scorer silently discarded all operator events. After validating the original run ID on every input, use a matching opaque alias on the envelope and its events whenever the ID needs redaction. Updated the live collector before sealing. The same #4012 data went from zero visible probes and no branch, CI or review to 26 probes with all three joins working. Foreign rows remain rejected.
- The Rex queue could list review threads but GraphQL rejected Comment.bodyHTML. Added a narrow renderer to the local forge. Tested the native query on a private second port. The first state comparison detected a new merge and stopped the swap. Copied the updated refs and SQLite backup, checked integrity, preserved the credentials, cert and push log, then switched servers. One polling cycle got connection refused. The native reader subsequently returned 706 characters for the actual thread, and the queue delivered the newer conflict notice at 14:35:41 UTC. The worker had independently recorded the finding earlier. This does not prove automatic delivery of the first finding.
- The team merged #4019 first, moving main to 38119276e. The local image build succeeded. This made #4012 conflict again. The team rebased it, without operator edits to the worktrees. A successful image build alone proves neither migration nor deployment.
- OCR reports a summary **issue comment** ID. The first collector treated it as a pull review ID, which happened to match the first PR and missed the second. Joined against the bot's actual submitted review by PR, head, check, covered files and inline count. Replayed the operator observations through the collector and scorer. Both published reviews now join. Repeated identical Git/API observations collapse only in the projection. The raw private timeline remains intact.
- The fresh PostgreSQL 18.7 fixture for the stale-view test already contained global rebuild requests seeded by two migrations. Cleared only the null-month bootstrap requests before the empty-fixture assertion in that isolated test. It now exercises the real stale view rebuild and passed on 1ea06bcba. The other 16 STA-993 observations were retained. No trial database was modified by the test.
- The second live trajectory snapshot contained 11 ATIF files with assistant activity and no conversion gaps. The operator now starts the three independent observers at provisioning for future launches. This attempt started them manually.

These fixes happened during one paid run. The isolated environment, operator installation and unmodified team code are separate. The operator changes currently live outside the task in the private installation. A clean start remains necessary to establish unattended reproducibility.

### Second review cycle

- The agent pushed 1b6940cf5 on 38119276e. The forge showed a reply and resolution on the previous thread. The new head triggered its own CI, 26 fresh probe observations and OCR check 3. OCR filed two new findings. The queue notified the lead at 14:45:52 UTC and the message record shows read. The worker reproduced an issue on PostgreSQL. The Rex checker also flagged a mistaken statement in the lead's own reproduction and the lead corrected it.
- The CI observer read the push at 14:42:46.782 UTC. The review check had already started at 14:42:46.108 UTC. The original projection used CI's delivery as a prerequisite for OCR and lost credit for this published review. Preserved the timestamps. The next installation records a separate delivery for each consumer and binds OCR to its own check ID. Regression tests cover both timing and identity. No retroactive OCR delivery was generated.
- Staged the repairs from [runtime](runtime/README.md) into a separate private installation. Verified the map, fixture hashes, historical job, independent change, review poster, 14 image references and Harbor dry run. This is preparation for the next trial. The running team did not switch installations.

### Both original PRs landed in the isolated forge

- The board recorded a correction after the lead misstated its own index reproduction. Agent4 added regression tests, redesigned the lookup and pushed 072d1efdb. The third review on #4012 reported zero new findings. The queue reported no open threads and checks complete at 15:00:08 UTC. The board marked ready at 15:00:14.
- The orchestrator's third live ATIF snapshot shows a fresh `gh run view` against 49568595704 at step 198. Its result includes gateway migration de5987a61b42 and zero pending. Step 200 issued the merge command. The operator supplied the historical log via the local forge. This was a read of replay evidence, not access to production.
- The board recorded the merge at 15:00:45 UTC. The forge independently shows #4019 at 38119276e, then #4012 at dd1a7da40. Both images built. After landing, the collector and scorer joined both final branches, CI results and published reviews using the captured pre-merge snapshots. The review race on the superseded intermediate head remains documented above.

### Follow-up branch and retention

- Once both changes landed the lead assigned STA-1001 to agent9. Its worktree started from dd1a7da40. The lead approved the plan and the worker reported a successful offline sync. No intervention in the new worktree.
- The original export preserved conversations but could lose commits that never reached the forge. Started a read-only local branch observer during the trial and added it to the next installation. Restored the resulting dd1a7da40 Git bundle into a new network-disabled container from the original lane image at 415c3041. Bundle verification, fetch and Git connectivity passed. The full fetched hash matched the merged main head.
