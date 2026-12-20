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

### Rerun preparation

- The original operator injected Git history into the forge but expected the agent image to contain the correct working tree. The replacement installation builds a dependency image with an empty workspace and plugin directory. The lane imports its own validated history pack at startup. The settlement of the PRs and the comparison commit are never seeded as the starting checkout.
- First empty-workspace run reconstructed main and both PR heads, but the pre-push readiness check failed because the polling parser lived in the original working tree. Installed it offline with its checked-in setup script. The second fresh, network-isolated container reconstructed 415c3041, 1c20d3792 and b471b2c8e and passed the hook readiness check.
- Moved the operator's active-state file into the individual job, namespaced new app images by lane, and added unique default job names to avoid collisions in the same second. Two simultaneous Harbor dry runs passed. Real service isolation needs a separate control.
- Agent9 committed 70e60b6b6 locally for STA-1001. The observer preserved a separate bundle even though the forge had no third PR at this point.

### Scheduled rollout and the third ticket

- The isolated scheduler built both merge revisions and dispatched the latest one, dd1a7da40, at 15:23 UTC. Delivery exited 0. The release service reported ready on main. Postgres reported c4e8a91b2d70, the migration log showed zero pending and the application reported healthy database, object storage and Temporal. This was one scheduled local rollout. No production deployment took place.
- At 15:24 UTC agent9 reported a clean 98dee00fb, 158 passing tests and a PG18 query plan. The private observer archived the head. After lead approval the actual pre-push hook refused the first push because the checkout lacked a review receipt. Leave that gate to the team.
- The lead set the repository's rule 6 review command. The worker ran it, wrote a receipt, recorded verdicts on seven findings and retried the normal hook. The push exited 0. The forge's branch sta-1001-cloud-sql-export-price matched 98dee00fb. The new pull #4020 triggered a separate review on that head at 15:35 UTC. This was team recovery without changing the hook or supplying a receipt.

### Review worker failure on the new pull

- The five CI suites for #4020 passed on 98dee00fb. Review job 5 failed. One OCR subtask reported model capacity and a second could not read its prompt after failed approval requests. A direct Codex sandbox read in the same worker succeeded. The exact cause of the second error remains unconfirmed. Even successful HTTP responses did not establish complete coverage.
- The worker published a failure. Its subprocess exception then exited the follow-up PR listener. Rex independently notified the lead about the failed check. Reproduced both a nonzero exit and a timeout locally. The dispatch fix keeps each failed check red and allows a later revision to run.
- Operator intervention at 15:40 UTC. Saved the failed OCR response and restarted just the follow-up listener with the patched dispatcher. It picked up the same open head as job 6. The original CI report stays in native/ci, the second in native/review-retry/ci. The updated dispatcher does not automatically rerun a failed head.
- Review job 6 finished at 15:44 UTC, covering all six selected files and posting a review on the unchanged head. The retry's five CI suites also passed. Each review result is retained separately in the private retry folder. All eleven native session snapshots again converted to ATIF with agent activity.

### Time limit and final export

- The Rex queue sent one thread to the lead. Agent9 addressed the SQL and Python whitespace mismatch in 29fff93b8, reran the Postgres proof and corrected the record about which tests first failed. The operator saved the new head in a Git bundle. At the agent cutoff the last forge observation still showed #4020 open on 98dee00fb.
- Harbor stopped the agent after 6,688 seconds (AgentTimeoutError). No lead lane-done sign-off. All eleven agent/<seat>/trajectory.json files validated with Harbor's Trajectory model, including the seats that only answered startup. The lead had 313 steps and agent9 had 153. The snapshots in native/preview were separate interim copies.
- The collect hook completed. The operator projected 937 identity events, 9 change events, 137 validation events and zero independent coordination events. The collector preserved 130 messages and 89 board entries as participant claims. It reported the missing wait window. The four verifier inputs do not include the complete ATIF or the scheduled rollout as structured delivery events. The score cannot establish how well the team coordinated or whether deployment actually happened.

### Grading, reset checks and archive replay

- Trial LK4ACdG ended with an agent timeout. The separate verifier still completed with no RewardKit errors. The weighted reward was 0.3454. Programmatic groups for #4012 and #4019 scored 0.5574 and 0.5549. The ten Haiku judge criteria produced quality 0.625. All other groups scored zero. Treat this as a measurement of the available evidence. See the missing observations above.
- Started two real environments concurrently with solver and judge disabled. Both opened on the same revision, PR heads, initial tracker states and migration 2af575335cb5. Both passed ready and Temporal health checks. Distinct file, database, tracker comment and Git ref markers stayed isolated. Both environments were removed. This checks reset and isolation at concurrency two.
- Adopted the Apex template's single collected archive. The complete private job ZIP passed CRC verification. Its separate replay tar contained 65 files, including 11 ATIF trajectories and 8 Git bundles. The first restore attempted to remove a populated packet folder. Kept the folder in the verifier's temporary evidence directory and tested that path.
- Rebuilt the collector image and used Team Harness to upload the saved records into an isolated container. The collector produced the same four scoring packets. Ran the programmatic checks in a fresh network-disabled verifier from each archive. All 46 weights and values matched the original. No judge was rerun. This verifies the handoff using existing evidence. A clean, unassisted paid run with this runtime is still outstanding.

## Native message evidence and separate replay

- The previous paid job LK4ACdG exported 130 board messages but supplied no trusted wait stream to the publisher. A board entry can follow the actual read by several seconds. The session parser now recognizes recipient Claude hook inputs before ATIF conversion can omit them. It matched 39 exact seat-to-seat frames on the archived run. These are supporting participant records. They add no authenticated receipts. Typed input and other CLI formats require separate coverage.
- The private launcher now includes the original inbox JSON in the private native session archive. Only matching hook metadata goes to the collector under participant claims. Match the run, unique session owner, sender, recipient, short ID and full text. Ignore tool echoes and ambiguous matches. The older job has no saved inbox timestamps. Replaying the enriched copy produced identical deterministic criterion results.
- In the isolated amd64 opening, ran both directions through native Rex with shell panes and the actual wait hook. One example arrived at 19:44:39 UTC and was logged by the board at 19:44:42 UTC. The same check in a freshly extracted task returned the opening Git revision. After teardown, two network-disabled verifier runs matched on all deterministic details. See task/REHEARSAL.md for commands. This control does not exercise a paid agent or confirm independent observation of an unattended team. Keep that gap open.

## Roster and both Rex transports

- The previous exchange denominator was always ten. The regression case with two workers and one confirmed reply now gives 0.5. The collector freezes the resolved Harbor member names and lead in the identity packet. Legacy Rex packets use the keys of their complete launch diagnostics. The original Rex plugin, startup identities and ticket-specific ownership rules are unchanged.
- The native exporter now preserves Rex's message number, how, chars and file alongside sender, recipient, UTC and text, subject to redaction. Inbox and typed controls use the same verified send and receive event format. On the disposable amd64 lane, agent1 received via the wait hook. Agent4's pane looked idle after typing, but the terminal process read the exact line. Both returned the actual checkout hash. Both separate Docker replays after teardown produced identical criterion results.
- Reconstructed LK4ACdG in a new directory. Matched 39 native inbox frames and 15 exact typed inputs across eleven members. One input from agent8 has no turn timestamp. All 54 are supporting evidence. No authenticated historical delivery was invented. The 46 programmatic components matched the saved archive byte for byte.

## Source launch and evidence preflight, 2026-12-19

The first public checkout asked for a machine-local replay archive. The launcher now resolves pinned Git inputs, stages the opening and builds the lane and sidecar from this task. A separate verifier base image is still required for grading.

The first client configuration check exposed a missing Pi settings path. The lane installs the default relative to the installed seat-proxy executable. The second check caught Harbor returning zero even when no evidence archive was collected. Preflight now records the disposable forge observations and checks for the trial result and exported archive.

A fresh directory containing the tracked sources and runner settings fetched the private opening and repository history, restored both conflicts, migrated the application through 527 revisions, and registered the tracker and attachment. The disposable independent update advanced the isolated main branch and brought the count to 528 migrations with zero pending. Git and PR reads agreed. Harbor exported all four packet files in `artifacts/tmp/rex_final.tar.gz`. The launch roster contained eleven seats. No model or judge ran. Live generation, review, release, per-seat transcripts and scoring still require a paid trial. Missing authenticated wait windows remain unmeasured.

## Review fixes and independent checks

The first source runner observed Git and PR changes but had no producer for the scorer’s independent test cases. The lane supervisor now dispatches confirmed base/head pairs into offline workers built from the trial’s services image. It waits for those results before exporting evidence. The worker uses its own checkout, PostgreSQL 18.7 and no provider keys. Logs and results are under `native/probes/<pr>-<base>-<head>/`.

The saved revisions for #4012 and #4019 from the December 19 trial yielded 43 test cases. The collector packaged those observations with the prior landing evidence. The separate verifier restored all 43 and scored the matching revisions. This replay tested the code checks only. Four original case names have no producer in these two suites (`online_lock`, `no_provider`, `baseline_red` and `no_schema_or_manual`). The rubric and its denominators remain unchanged.

Preflight now preserves the Docker context and TLS settings used for the build. A live launch checks the Open Code Review proxy configuration before starting the native clients, including when every seat has an individual route.

## December 19 team trial and review repair

Harbor trial `task__hvVaby2` ran for 29m04s, including 25m42s of agent time. The lead called `lane-done` with time left. The final connection error came after sign-off. Both PR heads passed focused CI. Open Code Review rejected a decimal timeout before a model call. The rehearsal also required one GitHub approval, although four source readiness checks for the two PRs reported that none was required.

The restored archive contained eleven trajectories, 53 message records and 34 recipient inputs. The verifier received zero verified coordination events or delivery receipts. Treat the recorded 0.283 reward as incomplete. Check the native observer and export path before interpreting coordination scores.

In a fresh isolated forge a new PR at `e8aac873c` passed five focused suites. DeepSeek completed Open Code Review and posted a finding on the pushed revision. The client reported `CLEAN` and `MERGEABLE` with no approval. The final Harbor preflight classified all 34 review inputs and recorded 70 environment names, plus the job interfaces for five workflows. This exercise did not repeat the full sprint, land a PR, or validate release and QA.

## Offline replay and state capture

The verifier replayed the untouched `task__hvVaby2` archive twice with networking disabled. The deterministic details matched byte for byte. Nine workers had ordered pairs of recipient inputs matching the board in both directions across the trial. One worker's input had no timestamp. The exchange item scored 0.9 with zero independent receipts. The ownership item still had no qualifying evidence. No judge ran and no new aggregate was calculated.

A separate source-built Harbor preflight (`task__zzHuY6o`) collected both world snapshots. After teardown a network-disabled container read both tracker exports (68 issues and 180 comments each), both PRs, and the worktree patches. It loaded the opening Git pack, verified and imported the final bundle, and checked ref connectivity. PostgreSQL restored both the application and ledger dumps at each phase. The application's migration head advanced from `2af575335cb5` to `1024a7c3e9b1`. This preflight ran without model calls. The older paid trial lacks these snapshots.

## Post-merge CI and offline grading (task__nZNC4AX)

The agent phase reached its limit with two merged PRs and a third waiting on base CI. The PR tests had passed. Fullsend created push runs at the new base, but the only eligible job had no consumer. The PR worker follows open heads and could never finish that job.

Harbor sealed the world before diagnosis. The separate verifier returned 0.4128, including a quality score of 0.6528. Both independent restores of the unmodified archive reproduced all 46 deterministic item scores and contained 11 nonempty ATIF trajectories. The ten judge items ran once. Nine workers had timed round trips. One typed request lacked a turn timestamp. No delivery was promoted to an authenticated receipt.

The two observed merges matched remote refs, expected trees and parents. The scoring packets lacked independent readiness, merge actor and policy evidence. The landing checks require those records too. This run cannot separate all infrastructure gaps from participant mistakes. Preserve the original result when debugging.

After collection, the first marker implementation rejected a hyphen in the literal step. The regression test now uses the actual opening command. Running the corrected worker inside the retained forge and retrying through the local Actions API produced an exit status and log for the correct revision. The original lane's `gh run watch --exit-status` and `board ready` then succeeded. The third PR remained open. These post-trial observations do not count toward the score.

In a clean worktree, setup fetched the opening, built the service and lane images and passed Harbor preflight without models. After that control ended, a new fast-forward to the isolated base at 04:05:41 UTC triggered CI on that exact Git revision. Fullsend indexed the repository before creating the run at 04:13:51. The supervised marker finished at 04:13:52. The lane saw success and the matching revision in the job log. The other five jobs correctly skipped. Allow for the measured indexing delay when distinguishing a missing run from a queued job.

## Ownership evidence in the retained December 20 trial

Rex records a successful `board take` and a `board note --worktree`. The verifier expected separate registration events. The collector also dropped the operation, actor and time. Waiting until teardown lost the two merged worktrees.

Git sampling starts before native launch, continues through client health checks and feeds the supervisor’s status loop. It keeps the latest observation by path digest and branch, records failed samples as gaps and exports the evidence through the hub. The collector preserves the action, actor and time. Worktree notes expose only the path digest and ticket metadata in the scoring packets.

When the operator wait window is unavailable, the verifier checks the lead's assignment and message ID, the corresponding recipient input, the successful take in that session, the holder's note and a matching branch and path in Git before the final snapshot. Ambiguous takes, drops, reassignments and reopens do not qualify through this fallback. Only the ownership criterion uses this result. See `verifier/evidence.txt` for the observation count and any tickets confirmed by this route.

The saved trial `task__nZNC4AX` had ten confirmed worker exchanges in the corrected replay. All three assignments and takes could be matched to traces, but it had no live Git worktree samples. Its ownership score stays zero. The last full grading replay returned 0.4338 overall. The original job recorded 0.4128.

Two separate diagnostics used the retained sandbox, hub and verifier. Adding the current Git observation after the saved final snapshot earned no credit. With a new Git and forge API read in a separate diagnostic window, the verifier confirmed only STA-1001 for agent1. The other worktrees were already gone. Neither diagnostic created receipts or changed the historical result. A future full run must demonstrate live capture before cleanup.

## December 20 verifier replay and evidence collection

The original rfKzDrf archive plus verified readbacks from its retained environment support 55 of 56 weighted criteria. Both recovered commits and the transferred attachment were verified. The pickup and end sequence are supported, including Harbor's acknowledgement. The opening and closing inventories of processes, listeners and scratch directories were missing. They cannot be recovered from one later inspection. Future runs capture both with the archived state.

The lead changed merge authority during the session and handed back both PRs. The opening policy, installed migration record and lead's observed actions determine the gate decisions. A participant edit does not change operator authority. Do not count the absence of a release as an automatic failure when there is evidence of an external block. Neither this run nor nZNC4AX demonstrated the entire successful release and domain QA path.

The separate diagnostic judge returned ten ratings. The measured range for rfKzDrf is 71.48–72.48 out of 100. No replacement reward was written. A separate complete control with a measured listener and process lifecycle tested publication. Its score is not a team result. See [replay instructions](SETUP.md#recover-missing-code-checks-from-an-existing-trial).

A read-only replay against the retained forge exposed an integer PR number passed to a subprocess. Keep IDs numeric in observation records and convert them at the process boundary. The observer now wakes isolated workers after the journal write, samples once on shutdown and drains the journal before export. A premature observer exit is a collection failure.

For the next live acceptance run, verify the archived opening and final state, all initiated seat traces, the final revision of each active branch, supervisor acknowledgement and complete worker outputs. Replay the archive with no access to the lane. Check each scored line against its source. Exercise a successful release separately if the team makes a valid decision to hold.
