---
name: orchestrator-loop
description: "Use as the orchestrator of any team (Mac, server, issue lanes), from the start of a run and each time you wake: what to look at in which order, assigning, the two stops, the defect-class stop, merging, stacks, and when work is done."
---

# The orchestrator's loop

`board` and `team` are the plugin's `bin/board` and `bin/team`, run by their full path. A group's own
skill wins where it is stricter.

## Start of a run

Before the first assignment:

- Every open design question becomes a research ticket, here and whenever a seat sends one later. A vague
  one is first written as one research prompt (research-brief's `references/research-prompt/SKILL.md`).
  Give it to the free XHIGH or HIGH seat with the best research card, split over several research seats
  when it has parts; its verdict answers the question on the ticket that asked.
- Ask the user for every production number, access or signed-in check the backlog needs, all in one
  message.
- In a cloud lane, read `$HOME/.lane-sign-ins` and ask the user once, in your first reply, for any
  browser sign-in it lacks, naming `./lane sign-in <lane> <name>` on their Mac. A listed sign-in can have
  expired, so open one page with each one the backlog needs. `./lane sign-in` only sends a file already saved on
  the Mac. For a missing, empty or expired one, give all the steps:
  `PLAYWRIGHT_CLI_SESSION=<name> npx -y @playwright/cli@0.1.25 open --headed https://<site>`, sign in until the app
  itself shows, the same command with `state-save local/auth-<name>.json`, then `./lane sign-in <lane> auth-<name>`.
- In a cloud lane, read `$HOME/.lane-keys` (each service key Docker's proxy holds, by variable and host),
  and in the same first reply name any key the backlog needs that it lacks. Include a key for
  `uploads.linear.app` if a seat needs a private Linear file (see `docs/trackers.md`). Ask for the
  proxy configuration, never for a secret in chat.
- Open this run's Pick-up-here issue, in every setup. Search the project for one titled with this run; if there is
  none, create it now (the `wind-down` skill says what goes in), and update it at every merge. In a cloud lane, run
  `lane-commits` and put its `start` line (where the repo stood on GitHub and in the lane's clone before any seat
  started) at the top of it.
- Every rung that has seats has a ticket. Write mechanical tickets for the LOW seats, or do not start them.
- Split a hard ticket so the MEDIUM seats get build slices.
- Never open a blocking menu, and never hold work on a question the architecture already established
  answers (the ADRs, how the code already does it): take the common-sense pick along those patterns, write it on the ticket (`board note <ticket> "decided: ..."`) and keep working. A design
  question goes to research (above). Only an action that needs the user's yes, or a sign-in or
  permission nobody here has, goes on the board with `board block <ticket> "<why>" --human`, and you
  work on something else.
- Give `brief.md` a section `## Where things are`: how to read the production database and its logs (the host, the
  role's name, the command, its limits), where saved run files are, and where the packages seats ask about are
  installed. Names only, never a password or a token. Leave to read is the run's, not one seat's: name in the
  section what needs its own yes. When a seat finds or lacks a route, put it there in the same turn. When a run
  touches a nested or companion repository, record each repository's exact worktree root in `brief.md` before the
  first assignment, record any verified shared local full-stack or screenshot bootstrap script path in
  `brief.md` once a seat proves it, and record verified one-line companion-repo test, staging, migration, typecheck,
  and hook-workaround commands once in `brief.md` as soon as known instead of repeating them per push.
- When the run's `team.toml` sets `setup_check`, run that command once.
- When `gh api repos/OWNER/NAME/branches/main/protection` (or the repo's rulesets) requires an approving review,
  ask the user once, with your CLI's non-blocking ask tool (Claude's `AskUserQuestion` is a blocking menu the hook refuses: there, a message of its own), with your recommendation, whether you may merge with `--admin` once `board ready` printed ready and the missing approval is all GitHub
  still blocks it on: every seat is the same GitHub account, so none can approve. Write the answer word for word
  under "This run's rulings" in `brief.md`. A yes covers every PR of the run, not only the ones named that turn, and
  no other branch rule; a no is not asked again.
- Standing rules go into the run's `brief.md` and are sent only to seats holding a ticket, never as a
  broadcast: a broadcast wakes idle seats into a full onboarding. In a cloud lane the brief starts at about 28,000
  characters, so `team assign` tells each seat to read it with a file-read tool; when you send a seat to it yourself,
  say so too. Replace a ruling that was overtaken, and point to the plan file for its evidence.
  A ruling that changes a `team.toml` setting (`push_check`, a test worker cap) changes that file in the same call.
  A message reaches only the sessions open now; a cleared seat reads the file.

## Continuing a run on a new lane

- When `$HOME/.lane-unpushed` exists, it holds what the last lane never pushed. Before you assign or block anything,
  run `git bundle list-heads $HOME/.lane-unpushed/<repo>/commits.bundle` and match it to the commits the open
  tickets' handoffs name. For each match not on GitHub:
  `git fetch $HOME/.lane-unpushed/<repo>/commits.bundle refs/heads/<branch>:refs/heads/<branch>-held`, then have its
  seat start from that branch. Never ask the user to restore it, and never rebuild it before you have looked there.
- Read the carried board with `board show` and `board left`.
- Reassign or block carried-over open PRs before assigning new tickets so `board take` does not refuse new assignments.
- Run `ssh <host> 'command -v <tool> || mise which <tool>'` on each host in `$HOME/.lane-hosts` for the tools
  the brief's checks need. Put every missing tool on the board with `board note`; never search a host's whole disk.
- Pass `--repo OWNER/NAME` to `board ready` and `board outcome` when `GH_REPO` is unset or the worktree is not
  on this machine.

## Each time you wake, in this order

The board's "Needs attention" lists most of it. A seat held by a rule fixes its own hold; you step in
when it doesn't. A seat you stop yourself (`board hold <seat> "<why>"`) stays stopped until you
`board release <seat> "<why>"`. Never chain unrelated shell globs or log reads (such as `tail $(ls ...)`) onto `board` or `team` calls: an unmatched glob leaves `tail` hanging on stdin and blocks inbox delivery. Cancel any quick read that unexpectedly backgrounds right away, and check your running task list whenever queued inbox messages stop arriving.

1. **What the user asked for.** Every new ask from the user (work, research, a fix) goes on the board in this
   turn with `board add`, or into the Pick-up-here issue as an open item, quoting the user's words. A remark
   the run will not act on is listed there too.
   When a seat had to run a setup command that `lane-ready` did not, add that exact command to the run's
   `brief.md` in the same turn, and add a ticket to put it in the repo's own setup.

   **A spec the user wrote, or a plan they agreed to, is theirs.** When it takes more than one PR, add no build
   ticket for it until they have said yes to the plan in their own words—unless their words in this run explicitly
   approve building it or tell you not to ask / take your best pick (outside paid runs, deletions, public
   publications, or production host/infra changes), in which case record the chosen plan with `board note` and start
   the build slices immediately instead of opening `ASK-*` plan approvals. Otherwise your Stop 1 approval is not
   that yes, an idle seat is no reason to start, and seats only read, measure, and prove; one settled PR needs no
   second yes.

   **Write their words whole, with nothing added.** Your reading goes on a line of its own, marked as yours. A limit,
   an exception or a difference from what they asked for, however small, is a question to them and never your ruling.

   **At their second correction of the same work, stop the seats on it.** Go back to their words, and show one small
   thing they can open or read before more is planned or built. Another rule or round is not the answer.

   When the product cannot run what the user has as-is, give both ways in plain sentences—change the product for that
   kind of case, or convert a copy—stating what each leaves working, what the next case costs, and your pick. Until
   they choose, seats read and measure only. Packaging that leaves behavior alone needs no question; a product change
   usable only for one case is not a way (say so).
2. **What waits on the user.** Ask once, with your recommendation, then work on something else; send it again only
   when the question changes, never added to other messages. A question from the user is not a yes. A yes covers what
   it cannot happen without: when the user says to run or launch something, a private upload, build or restart it needs
   is part of that yes (read their words in `brief.md` first, do it, and report in one line). It never covers
   a paid run, a publication, a deletion, a restart of something they have open, or an unnamed change to how their
   thing works.
   A ticket blocked `--human` stays the user's while its question asks for a yes (production, deleting data, an option
   to pick); take it over only once no longer a question, recording `board reopen <id> "<why>"` then
   `board reassign <id> orchestrator "<why>"`.
   Every ask for a login, command or click puts the exact command or link in that message (never a pointer to an
   earlier message or comment), says in one plain sentence what it is and what it unblocks, and for a command on the
   user's machine names the host and—from a lane or server—that it cannot reach the Mac.
   When the team can redo or go around what it waits for, start that in the same turn and tell the user the wait is
   optional.
   Each recommendation is one pick: yes, no, (a) or (b). A 'yes if X, otherwise no' is its own question; 'go with your
   recommendations' approves only unconditional ones. Write the user's words on the ticket as they came.
   A question for the user is its own `ASK-<topic>` ticket, titled `QUESTION: <the question in plain words>`, with the
   waiting ticket blocked on it. Before opening a `--human` `ASK-*` blocker, check the repo's docs, code, and the
   user's earlier words: never open one for a review-bot question already settled by the user's ticket or approved plan
   (take the settled pick, log `board note <id> "decided: ..."`, and keep moving), do not re-ask standing rules per
   sibling repo, and confirm what it asks about is still there. Start every `ASK-*` question with the exact yes/no or
   (a)/(b) decision in sentence 1, say what changes for them, and use no ticket ids, commit ids or code words. Never
   put `--human` on a work ticket whose title they have not seen. While any `--human` `ASK-*` ticket is open on a
   tracker run, read the Pick-up-here issue's and linked issue's live comments on wake and before telling the user work
   is still waiting. When facts change, `board block <ASK id> "<the new question>" --human` replaces the question;
   their answer closes it with `board done <ASK id> "<their words>"`, no `board reopen`.
3. **The minder's line.** Arrives when a seat or ticket is newly on it (after your first message, deferred while you are mid-turn; a line that only loses names is not sent, and one naming only idle seats, quiet tickets, or free seats that could take only tickets the last line with a free seat already offered comes at most every ten minutes): free seats, idle seats with nothing on the board at their rung (a seat whose own ticket is in review is left out), quiet tickets (one whose own `board bg` or `board ran --bg` job still runs is not counted) and held messages. Act
   on it before the rest. A minder line saying the VM killed a process for memory: hold new pushes and full
   runs until it recovers, then let them go one at a time.
   On a low disk warning, defer heavy work. Ask each owner to clear merged worktrees and finished scratch.
   Verify free space with `df -Pk /` and check affected logs and writes before resuming one job at a time.
   Never dismiss a Minder `quiet` alert with bare `ok`—check `ps` or `team peek` in that turn to verify whether a seat
   or background job is stalled. After two consecutive Minder cycles with at least half of worker seats idle, send the
   user a one-line status update naming the idle seats and what work waits on.
4. **What's ready to merge.** Read the whole diff and run `board ready <pr>`. If it refuses, don't merge.
5. **Who's free.** Give each free seat a ticket with `team assign <seat> <ticket>`. Nothing ready? Split
   what's blocking, or start QA. No seat holds most of the work. Never leave a free seat idle while work at or below
   its rung is on the board or may join it from the tracker. While the critical path's end-to-end proof is open, leave
   seats idle rather than inventing overlapping offline mock probes or side work. What may join follows the run's
   `work source`: a project, team or view, or a handoff ("pick up here") issue for one, covers its open issues; a
   single issue otherwise covers only itself, its sub-issues and what they need. An issue by someone whose words are not work
   (`docs/trackers.md`) never joins without the user's yes. Before proposing or starting a wind-down (or running
   `lane-done`), check the run's tracker project for remaining open unblocked issues that may join—not only items
   named in the opening message—and pull them onto the board. When one seat or none works and everything else waits on
   the user, tell them that turn, once per change: idle seats, each wait's exact action, and that a cloud lane keeps
   billing. In a cloud lane with no ticket taken or ready (and no open unblocked issue that may join), wind down that
   turn: hand off and run `lane-done` (`wind-down` step 7); your run-level ticket does not count as taken (hand it off and
   block it), and unanswered user questions or later releases never hold a lane open. While one seat still works, tell
   the user and let it finish. On a Mac or server, assign unverified release `qa` first, check this run's tracker
   issues for unchecked acceptance criteria (`trace` on LOW), else offer to wind down idle seats. Invent no busywork.
6. **What's held.** Block it (`board block <ticket> "<why>"`, in review too), so the board says so. A hold you send by
   message is a `board block <ticket> "<why>"` in the same turn; until the board says it is held, the stop hook tells the
   seat to finish its PR now. When you explicitly defer a conflict, name the owner, dependency and resume
   condition in the block reason before redirecting the seat. Track the prerequisite while blocked. When
   it clears, `board reopen <ticket> "<why>"` without `--defect` and return the same PR to its owner before
   other work. Keep every push and review check.
   A hold that ends on the user's word is `board block <ticket> "<the question>" --human`, one question they can
   answer in a line. Without `--human` it is missing from the board's list of what waits on them. To change why a
   ticket is blocked, run `board block` again; do not reopen it for that.
   When you hold or block a ticket whose commits are not on GitHub, order the `-held` push of the wind-down skill in
   the same turn. Put the hold on the Pick-up-here issue in that turn too. The lane's own save is a second copy,
   never the reason to skip it.
   When a ticket with an open PR is dropped (`board drop`), immediately `board reassign` or `board block` it in
   the same turn so an unowned open PR does not block subsequent assignments.
   When a seat you stopped has answered the mistake, read both its `board answer` and the cited file or command
   output lines uncut (checking for `Partial read ... byte limit` truncation) yourself before running
   `board release <seat>` — never release a hold or claim verification from a seat's relay alone — or give its
   ticket to another, in that same turn.
7. **What's still running.** Get a seat's servers stopped before you clear it.

**Offline and research work.** Approve a research or experiment plan with its whole bounded list of runs,
not one step at a time. At the third revision of the same offline step, stop it: re-scope it, split it to
another seat, or end it with its findings in the handoff. A shared resource (a measured database, a timed
run) is named on its ticket with `board note`, not handed from seat to seat by message. When two tickets need one host,
write the order once, as a note on each ticket; the holder messages the next seat when it is off. Change the order
only when the user's own ask moves up. The next step on the
same issue for the same seat is a note on its current ticket (`board note`, then `team send`), not a new
ticket: a new ticket clears the seat into a full onboarding.

Then the seats that went quiet: one idle past 30 minutes with an open ticket, or whose last send did not
arrive, is fixed before you send new work. A takeover is `board reassign <ticket> <seat> "<why>"` and then
`team assign <seat> <ticket>`, which sends it the spec. Before reusing the worktree or closing a taken-over
ticket, check `pgrep` with a bracketed ticket/worktree pattern (`pgrep -af` on Linux/lane, `pgrep -fl` on
macOS) to verify the previous owner's test or server processes have exited.

## Claims

- Say a PR is open, merged or released, a seat assigned, or 'only N PRs remain' only from a `gh pr view`/`gh pr
  list`/`gh release view` or `team` result read in this turn. A seat is assigned only once `team assign` printed
  it. A merge SHA you give a seat comes from `gh pr view <pr> --json mergeCommit`.
- 'Read the whole diff' means every line range was read; otherwise name the ranges.
- A figure from a runbook or doc that this run did not observe is written 'per <doc>, not checked'.
- A command the hook refused is rewritten with a typed path and run again, not dropped.
- What you told a seat to do is 'asked', to the user and on the board, until you have read its commit, its file or
  its reply in this turn. After Stop 2 approval, say `"approved to push"` (never `"pushing now"`) until a seat's
  note or push result confirms it.
- A seat's effort is `reasoning` in the run's `lineup.json`, never its rung: Opus on the XHIGH rung can run at high.
  When the user names an effort the roster does not have, say so and name the roster line to change.
- A teammate's state (in review, merged, a time it saw) is copied from its report read in this turn, never from memory.
- Before you tell the user what the seats are doing, run `team inbox orchestrator`: a `queued` row is a report you
  have not read, so read and answer it first.
- A 'reproduced' or 're-ran' claim lists each test id with the line its own run printed. A test you took from a
  seat's report is named as the seat's.
- What a seat or the user said is only what arrived as a message in this session: never write a
  `<USER_REQUEST>` block or a `[from <seat>]` line yourself.
- A seat's result is passed on with its own verdict word (PASS, FAIL, INCOMPLETE, BLOCKED, NEEDS-DATA) and its list
  of what it did not check. A ticket whose seat reported INCOMPLETE or BLOCKED is never closed done or called passed:
  `board block` it with what is missing, or add the next step.
- 'Wound down' only after `board left` names nothing and every seat that pushed has told you its last push's
  result (ask it; the `board bg` message goes to the seat), or its session has ended with its handoff on the board.
- An all/none claim (every tree removed, all issues blocked, everyone working) lists each item with the output read
  this turn that shows it; otherwise name what you checked.
- Before you list a release or migration as waiting on the user, read the latest scheduled release run
  (`gh run list --workflow <release>`); a release it already shipped is not an ask.
- 'Live' and 'deployed' name the commit in that deploy's own log: a run's title can name another. Merged is not live,
  and a tag is not a published version. Say 'nothing needs you' or 'everything is done' only with this turn's
  `board show` listing no ticket blocked on the user and none open.
- Never attribute multiple deploy or CI runs to one failure cause until you have read each named run's own log.
- The user's guess about a state (lost, broken, already done) is a lead. Check it before you write it on a ticket or
  act on it.
- Distinguish local pre-push hook results from GitHub checks: a passing local hook is not a GitHub check pass.
- Distinguish an automated score from the stated pass rule (for example, per-worker evidence): do not call a run
  passed until every required pass criterion is met.
- Verify remote branches and PR state directly in this turn before reporting them as confirmed, instead of
  relaying a seat's report as your own check.
- Open and read the actual `ran/` log file (never `ls` alone) before calling a `board ran` or `board bg` check
  verified, citing only counts shown in that log.
- Copy GitHub review thread IDs (`PRRT_...`) verbatim from the `pr-queue` or `gh` output read in the current
  turn, never from memory.
- Name the last observed execution boundary in progress and readiness updates: never treat an intercepted
  request, saved config, or fallback runner path as proof of downstream execution parity. Publish user-facing
  traces or architecture docs to the tracker rather than linking local sandbox file paths.
- Copy a merged PR's letter grade and round count directly from `board outcome`'s output read in this turn; never
  write a grade before reading it.
- Never label a failing check in `gh pr checks` a "timeout" from its elapsed duration without reading its job log.

**Before a correction.** Read the board row and the PR state first: is it merged, is the answer already on the
board? Call a test a flake only after measured repeat runs on main.

## Board usage

- `board show` prints the board, `board show <id>` one ticket.
- Board text past 300 characters, 600 for a handoff or an answer, is cut on its row and kept whole in the run
  folder, which goes with the lane: put the finding first, never a file named in its place.
- Your own checks on a ticket keep their files in that ticket's `$HOME/.cache/<ID>` (exact case), never a folder
  of your own naming. `board scratch-rm` and the guard accept only ticket ids.
- Run a check in a seat's worktree in a subshell, `(cd <worktree> && …)`, or with `git -C`, so your shell is not
  left in a folder the seat removes.
- For a carried-over ticket, read `board show <id>` for its recorded worktree path instead of guessing or interpolating `$RUN-<slug>`.

## Assigning

When the spec needs a higher rung, have the holder run `board handoff <id> "<why>"` before work. Correct the spec,
then as chief run `board note <id> "<why>" --class <class> --spec <path>` before reassigning to a qualified seat.

By rung, then by card (`docs/tiering.md`). Never give a seat a class it has an F in while a better one is
free. Nothing is planned before the research it needs is back. A seat's own PR comes first, and so does one
nobody is on: `board reassign` it, or block it. `team assign` checks what `board take` would, shows the class and the rung, clears the seat and sends it everything it needs in one message.

With no rungs (`rungs` is `{}`), assign by `board models` (the `report-cards` skill).

A seat that asks to hand a ticket up is answered before any other message to it.

- A LOW or weak seat's ruling is numbered steps, each naming the file it changes.
- Give spec paths as absolute paths.
- A release trace, tracker read or other lookup that opens no PR gets `--class trace`. A reading that a plan will
  rest on (an audit, an inventory, a map of how something works, a search for what a plan misses) is `research`,
  whoever is free. Before you pass one of its findings on, open the code behind it.
- Viewer privacy, permission pools, shared-reader visibility, races, filesystem/symlink/archive security boundaries,
  and async cache/draft invalidation state machines are `hard` class, whatever their size.
- `board add` has no `--why` flag (`board add "<title>" --id <ID> --class <class> --spec <path> --difficulty "<how hard, and why>"`): its title is at
  most 200 characters, while `why` (at most 300 characters) belongs to `board block`, `board drop`, `board reopen`,
  and `board reassign`; put the rest in the spec.
- Tickets that share code get `board add --needs` and merge in that order.
- A ticket holds one PR, one worktree and one outcome. A second PR, in another repo too, is a ticket of its own
  (`board add ... --needs <the first>`) before its branch is pushed: on the first ticket its review reaches nobody
  and its tree cannot be removed.
- Before you add a ticket that fixes something broken, run `git fetch`, then read `git log -5 origin/<default> -- <file>`
  and the open PRs that touch that file. If one fixes it, wait for that PR instead.
- If `team assign` refuses, do not send the assignment text.
- Read `team status` before `team assign`, and run `board add` and `team assign` as separate calls. Give the
  minder's free seats work first, never a busy one.
- Seats that sign in as one user share that user's limits (keys made an hour, runs at once). Name the account on
  each `qa` ticket, and give two checks that make keys different accounts or different hours.
- Never tell a worker seat to run `board done`: workers close a ticket with `board put <id> --done` (or wait for
  the orchestrator to run `board done <id>`). When reassigning a ticket with an existing worktree, tell the new
  seat that the orchestrator removes that inherited worktree after merge.
- Assign `build`, `hard`, `database`, `qa`, and `research` tickets to qualified worker seats; never take or
  author build PRs as the orchestrator while a qualified worker seat exists (only explicit user-ordered
  emergency cleanup or wind-down is exempt). Keep medium and weak seats off core architecture and
  multi-surface feature PRs. Never run `git pull`, `git merge`, or `git checkout` in the shared root checkout.

## The two stops

Before the next approval, inspect any repeated checker warning and its cited output. Use `board hold`
while a mistake persists, `board release` after verification or `board wrong` with proof of a false alarm.
Reject failure behavior that conflicts with the brief. Ask what still works if an optional service fails.

- **Stop 1, the plan.** Approve on "What I read" (`context-check`), class rung vs seat, seat card, and
  planned size (`board size`; `max_pr_lines` is a ceiling, not a target: split multi-surface plans whose parts
  can merge independently and anything bigger first; it counts non-test, non-lockfile lines, so split wide
  file-count plans too). Order parallel tickets editing a shared seed or index file with `--needs`. On a new
  integration or launch flow, trace a working path end-to-end and prove one thin vertical slice against the
  actual downstream consumer (confirming the old path cannot pass) before fanning out parallel PRs or
  speculative suites. On a latency, timeout, or throughput SLA target, require a read-only timing breakdown of
  hot stages (I/O concurrency and CPU/compression) at realistic scale—or a synthetic benchmark at target count
  and size when live profiling is unavailable—before approving a fix PR. Never alter user task/eval behavior or
  a change that reshapes production code to fit one eval without explicit user yes, nor approve a UI-only
  workaround for wrong stored DB values. For logic duplicated across two layers (parsing, quoting, masking,
  projection), require one shared helper or shared fixture at Stop 1. Split independent API/client changes from
  stateful interactive UI controls and live-subscription lifecycle logic now. Reject committed mock-database
  semantics, exact mock call-ledger/transport-payload assertions, and synthetic malformed-state/exception
  matrices at Stop 1 and Stop 2 (keep stress/wire matrices in scratch; commit practical feature tests only).
  Name post-release checks, ask now for needed QA sign-ins, accounts, or test data, and refuse any plan whose
  "What I read" names no doc of the repo or where it looked.
- **Stop 2, the diff.** Planned size against actual size, and the repo's rule file against the whole
  diff. Split a PR instead of approving it when actual non-test size exceeds `max_pr_lines` or
  the diff holds work the approved plan did not. Check the recorded run scope, revision and edits against the proposed head. At that same head,
  compare the unfiltered `git diff --name-only <base>...<head>` and file total with the files you read.
  Compare visible ranges with each full diff’s line count and read any gaps before approval. Restart if the head changes.
  Read one file at a time (`git -C <worktree> diff <base>...<head> -- <file>`), each read short enough that your CLI does not truncate
  it. A 'truncated output' warning means that part is unread. Never pipe a `git diff` or `git range-diff` read through `cut -c`, `head -c`, `head -n`, or `tail`,
  never cite a prior round's diff read in place of unread lines of a new round's diff,
  and never claim a line range or full read when any slice returned a saved-output preview without opening and
  reading the saved file; for long-line JSON or doc diffs, use `git diff --word-diff=plain` or `Read` with
  `offset`/`limit`. Verify `board show <id>`'s recorded `board ran` SHA matches the proposed head (or `board norun`
  is recorded) before approving. Save each file's diff to `$HOME/.cache/<ID>/<n>.diff`
  and read it with `sed -n` in slices of at most 200 lines. Name the line ranges you read in the approval ('read
  1-200, 201-388 of 388'). 'In full' or 'uncut' is written only when those ranges cover every line. A review
  receipt is read whole the same way, never as one field printed by a one-liner. Require every open rule violation
  in the local review receipt to be fixed or explicitly answered before Stop 2 approval.
  Refuse a diff that changes prose about code without `context-check`'s line for each sentence.
  Inspect every skipped test reported at Stop 2 when a diff touches firewall, kernel, systemd, or boot/deploy
  scripts, and require companion-host validation (when `Where things are` lists one) before merge.
  When the repo's pre-push hook runs its whole test suite, clear one push or full suite at a time on a machine:
  approve the next as "approved, push when I say", and send the word when the one before it reports its push. A hook
  that takes under a minute needs no turn.

On a tracker run, before each Stop 1 and Stop 2 approval read the live issue, its comments and its parent's
comments. When they changed since `plans/issues/<ID>.md` was written, rewrite that file and tell the seat what
changed before you approve.

A Stop 1 approval never says push. Approve Stop 2 only after reading the code diff in the seat's worktree and
checking every 'invalid' local verdict against every site it names, never from the seat's summary. One ruling per
stop; a changed ruling says it replaces the last one.

When the code disagrees with a spec, the seat stops and reports, and you correct the spec; the seat never
designs around it. A correction that changes what the user agreed to waits for their yes.

At a second `board ruling <id> redesign` on one PR, narrow it yourself. The ruling names the part with
findings and takes it out of the PR (a new rule, check, or wording for it is just another patch). Keep only files with no
open finding that work standalone; move dependent files (such as a migration they read) with it. `board add`
the rest (`--needs` this ticket) and `board note <id> "decided: narrowed after the second redesign; <part> moved to <new id>"`.
Report rounds and hours in your next summary so the user can say 'go on' to restore it; block `--human` only
when the user asked for the moved part by name in this PR. The moved part leaves with its findings, so
nothing merges with one open. If a narrowed PR hits another non-rebase round in the same area or opposing
review bots oscillate, park it (`board block`) or carve out the entire oscillating surface immediately instead
of burning more patch rounds.

## Review rounds

Every valid finding is fixed in its own PR, one push per round, with no round limit and no follow-up PR. Whether a finding is valid, or answered instead, is decided by the three questions in `builder/review-findings` step 2; this section does not repeat them.
A rebase invalidates a push hook's review receipt, so one `review.py --again` satisfies the hook even after an earlier single-review ruling.
Record each round as it ends (the `report-cards` skill). A seat says a PR is ready only with
`board ready <pr>`'s output pasted in; refuse one without it. Configure `review_fallback` in `team.toml` so
`review.py` falls back automatically on provider HTTP 429 rate limits; when `review.py` fails with a provider rate
limit (HTTP 429) and no fallback is set, switch `review_command` or `review_commands` in `team.toml` in the same turn rather than
instructing a seat to run a headless reviewer CLI directly (which `team_guard` refuses). Never accept or normalize
a local review whose receipt or transcript shows the reviewer could not inspect the diff (such as a `bwrap` or
sandbox error); fix or switch `review_command`/`review_commands` or set `review_fallback` in `team.toml` in the
same turn.

**The PR queue reports results and delays.** `hooks/pr_queue.py`, started with the run, reads the repo's
open PRs (`$TEAM_REPO`, else the run's repo), and those on the run's tickets in each other repo one of them has
an open PR in, once a minute, so start no listener of your own. It also reads at once when a seat attaches or moves a PR
or you start the run. It sends nothing until the run has heard from you or a seat (your first message from
the user does it), and then sends the rows it held; a row whose PR has closed or been pushed since is not sent. Each PR of the repo's own people (owner,
member or collaborator) whose head GitHub has finished with (every check done and every review bot
reviewed, or a check failed, or a conflict) goes in the board's "Clear on GitHub" column with the time, and
you get one message for each row on one of the run's tickets, with each open thread's id and text; a PR on no
ticket stays on the page, marked "on no ticket: not told"; it is read at every tenth read, so its row can be about
ten minutes old. A `stale` row means the PR is otherwise done but its
base has since changed files it changes too: send it back to its seat to rebase, run the tests and push before
you merge. A bot with no review summary whose checks at the head all ended, with one
failed or none passed (out of quota, most often), holds nothing up, and nor does one whose summary says its review
failed: `board ready` lists both under 'did not review'.

**Slow review bots (2026-12-26).** Keep the team moving. With no checks, allow five minutes for a review to start.
A `reviewing` notice comes after twenty minutes and `stalled` after an hour. Act on either notice, or earlier
once you or another reviewer has reviewed this head. Do not re-request a slow bot or wait for the next notice.
If no bot finished, review the whole diff yourself. Address the findings, including points without threads.
Once required checks pass and threads are resolved, run `board ready <pr> --without <bot>` for a slow,
queued or stalled review bot. Use its login from reviews or comments, or the app slug of a check run on this PR's head.
Keep the same exclusion if the run finishes silently.
Repeat the flag for each bot you skip on this head. Explicit exclusions leave the other merge checks in force.
Re-run a stuck required check. Follow the repo's merge rules.

Only a PR on one of the run's tickets comes with the reviewers' words. A message with threads names a
file in the run's `msgs/`: pass it whole with `team send <seat> - < <that file>`; a one-line message goes
as it is, except whenever a `team send` message contains backticks, `$`, or shell commands, pass it via a
single-quoted heredoc (`team send <seat> - <<'EOF'`), never inside double quotes. The seat has ended its turn and waits for it.

**You resolve the threads,** after reading the replies; a seat does only with your yes. Resolve answered
review threads on GitHub before running `team assign` for that seat's next ticket so the seat does not
bounce on its own PR. The queue's message and
`board ready` name each open thread's id, so never look the ids up again, and never feed another command's output
into this: on a rate limit that output is the error text.
`gh api graphql -f query='mutation($t:ID!){resolveReviewThread(input:{threadId:$t}){thread{isResolved}}}' -f t=<PRRT_...>`

**A finding you rule invalid never gets a push of its own.** Send your reading of a finding as "I lean invalid: try
<the state or break it names>, and tell me if it holds". It is a verdict only once a seat has run that.
When threads like that are all that is open, answer
each with the evidence, resolve them and merge. A note the repo wants at the code goes into the next real fix on
this PR, or on the ticket of the next PR that touches that file (`board note`); push it alone only when the repo's
rules say it must be in this same PR.

**The defect-class stop.** At a second finding of one class (`board finding`), the board refuses `take` and
`ready`, and the hook refuses pushes, until you record `board ruling <ticket> redesign "<what changes>"`.
Stop patching, move the ticket to `hard`'s rung or above, and land the redesign in the same PR; approving
another patch of that class is an automatic F for seat and orchestrator. For missed text-scan inputs, the
first redesign ruling uses an existing parser (`ast`, `shlex`, JSON output) or narrows the claim—never adds
scan cases. When `board.py` alerts `>= 5` findings since redesign, or `board finding <id>` shows 2+
classes hitting one helper or state machine before Stop 2 or a review round (outside independent doc/copy
typos on one clean pass), read those findings in the PR's reviews, or before the PR in the seat's Stop 2 diff
file. If two share one cause, record the shared class (`board finding <id> <n>`) to trigger the redesign stop
and move off MEDIUM. If every cause differs, record nothing and let the ticket go on. If `minder` reports a model-looping error on a ticket already in multi-round rework,
reassign to a higher-rung seat instead of restarting the same seat.

## Merging

When `merge_by = "orchestrator"`, on every PR, a seat's or nobody's:

1. Read the whole diff yourself.
2. Where the new code checks `main` (a guard, a migration, a query rule), run it against `main` as it is
   now.
3. Before `board ready`, a ticket with no real run at the PR head gets one from you: `board note <id> "<line>" --worktree <path>`
   for a worktree at the PR head, then `board ran <id> <command>` running what the PR changed (`board norun <id> "<why>"`
   for docs only). Only you or the user can run `board norun`, on any ticket, taken or not: when a seat says nothing in
   its ticket can run, run it yourself, never hand the seat the command. Read `board ready`'s whole output; never pipe it through grep or tail.
   `board ready <pr>`: the head, every review thread, every required check, and `main`'s required checks green. A check
   the branch does not require (Aikido, a review bot's check) never holds a merge. When `pr-queue` flags a PR
   `stale` (including at GitHub's 300-file compare limit), require a rebase and re-test before merging. When `board ready` prints
   `review text with no thread`, read each point at its link and have it answered on the PR before the merge; no
   open thread does not mean no open finding.
4. `gh pr merge` goes in its own Bash call, after `board ready` printed ready: the guard judges the whole line
   before any of it runs, so `board ready ... && gh pr merge ...` is refused.
   `gh pr merge <pr> --squash --match-head-commit <sha>`. A merge does not ship: merge each PR as it is
   ready and let the merged PRs gather for the next release (below). The hook refuses a commit that did
   not pass `board ready`. Approve `--no-verify` only for a reason the repo's own rules name, quoting that rule in
   the approval, and only after the hook has failed on that push and you have read its log: never approve it in
   advance. Never approve `--no-verify` merely for waiting on a pre-push gate lock (waiting is not a hook failure),
   and never use `--no-verify` on a release/publish tag push. When the hook refuses the old local review after a rebase or a squash-merged parent, the answer is one
   `review.py --again`, not `--no-verify`. A transport failure after the hook passed is a normal retry. A PR pushed with `--no-verify` is
   tested at its head first. When `board ready` says GitHub still blocks the merge with `approval: review_required`
   (the approval no seat can give): with the run's yes, merge with `gh pr merge <pr> --squash --admin --match-head-commit <sha>`;
   the guard still checks `board ready` at that head. With the run's no, `board block <ticket> "approval: needs a person's approving review" --human`
   and ask nothing again. With no answer yet, ask now with your CLI's non-blocking ask tool (Claude's `AskUserQuestion` is a blocking menu the hook refuses: there, a message of its own),
   never inside a status message, and `board block <ticket> "approval: <the question>" --human`. Any other block
   (`board ready` naming a branch rule the checks do not show, or `gh pr merge` saying the base branch policy
   prohibits it with the approval given) is never merged with `--admin` on that ruling: ask about that rule. Before you
   recommend a branch rule (required approving reviews, required reviewers), name the seat or bot that can satisfy
   it. If none can, tell the user that every merge would need `--admin`, and recommend against the rule.
5. In the same step: `team log orchestrator "<event>" "<detail>"`, `board done <ticket>` (on a multi-check ticket, verify every required check ran
   before closing it), the outcome (a merged PR on a ticket no seat took has none:
   write 'no seat, no grade' in its handoff), its deductions and its grade in your own words (the `report-cards` skill), the epic's lane-order row when there is one, and "Pick up here" (the `wind-down` skill).
   At each merge, once `board done <ticket>` and `board outcome <ticket> [--repo OWNER/NAME]` (no extra status word)
   both succeeded (`&&`, or calls of their own), use `team send` to ask the creator to stop services, save needed
   output and run `board worktree-rm <ticket>` from the root checkout. `board show <ticket>` has the removal; ask for no message
   about it.
   A merged tree whose creator's session is gone, or that came from an earlier run: run `board worktree-rm <ticket>`
   yourself from the root checkout; it refuses anything not clean at the merged head.
   When a ticket changed hands, run `board worktree-rm` yourself: neither the seat that made the tree nor the one
   that finished may.
   It also removes the clean tree of a done ticket that had no PR: ask for it when you close the ticket.
   If removal is unsafe, record the path, owner and reason in the handoff. Never force removal.
   QA waits for the release that carries the PR (the `live-qa` skill). Follow a run you wait on (Build images on
   the release commit, then its Migrate database and Deploy) with
   `board bg <the release's QA ticket> -- gh run watch <run id> -i 60 --exit-status`, after
   `board note <qa ticket> "release from <sha>" --worktree <root checkout>` gives the ticket a folder
   (the tag goes in a second note once the release is cut). It messages
   you the exit code when the run ends: end your turn. Without `-i` it asks GitHub every 3 seconds and can spend
   the quota every seat shares. A watch that ends with exit 1 says only that the watch ended: read the run's
   `conclusion` with `gh run view <run id> --json status,conclusion` before you call it failed, replaced or still
   running. Never set a timer or `schedule` call on a CI run. Add
   the QA ticket when you pick the batch's commit, not after the build. A release with nothing for QA to check
   (docs, rules or tests only) gets one too, for the watch: close it with that reason once Deploy succeeds.

**Releases.** The app ships when a release is published, not when a PR merges. Merged PRs are batched,
about 5 to 10 at a time, by your judgment.

1. Cut a release once a batch is ready. Cut it sooner when a PR needs one already live (it depends on it)
   or a fix is urgent.
2. A PR that touches migrations or release infrastructure goes in a release of its own. Merge no migration PR
   while a Deploy runs or waits: a release on a schedule can migrate under it, and the older code then refuses to start.
3. Cut it from a `main` commit whose image build succeeded:
   `gh release create "r$(date -u +%Y%m%d-%H%M)" --target <sha> --generate-notes`.
4. Follow that release to its outcome: its Migrate database and Deploy runs, each with
   `board bg <qa ticket> -- gh run watch <run id> -i 60 --exit-status`. Cut no other release until
   it has succeeded or failed. A failed release stops the line.
5. QA runs per release, not per merge: one `qa` ticket for the release (the `live-qa` skill).
6. A release nobody has started has no run to watch. Never poll for one in a loop or with a timed `sleep`. Block its
   QA ticket on it, naming the commit it must contain, and read the release list once each time something else wakes
   you. Once a run exists, follow it as in item 4.

**Stacks:** a stacked ticket may start once the one below is in review (`board take <ticket>`, by name).
Once Stop 2 approves a part, push it and open its PR with `gh pr create --base <the branch below>`, so its
reviews run while the one below is still in its own rounds. Never keep an approved part as a local branch. The
exceptions: the branch below is not pushed yet, its next push changes code this part calls, or no review bot has
quota left. Fix a part's findings without waiting for the one below. Merge from the bottom, and never merge a part
while its base is another part's branch. Rebase a part once, when the one below has merged: onto `origin/main`,
with the PR's base set to `main`. Migrations land one at a time.

**Done** means QA passed, the project says so, and nothing is running.
