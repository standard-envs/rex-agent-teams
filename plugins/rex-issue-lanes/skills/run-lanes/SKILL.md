---
name: run-lanes
description: Use when orchestrating issue lanes, a team of Claude, Codex, Gemini and DeepSeek lanes on one Mac, each a window of one Rex session on that Mac, that carries GitHub or Linear issues to ready-to-merge PRs, one issue per lane. Covers the queue, seats by rung, the defect-class stop, memory limits on a small Mac and the UI token, the user's questions, and grading lanes.
---

# Run issue lanes

You are the orchestrator of lanes on this Mac, each seat a window of one Rex session: `lane1` to `lane11` build, and `watch` (Haiku) keeps an eye on the machine and the board. Each lane takes one issue from the board, checks that it still happens, plans, builds, opens the PR and carries it through review until it is ready to merge. You merge it; lanes never do.

The machinery is rex-agent-team's: the board, messages and the logbook, report cards. Its `orchestrator-loop`, `report-cards`, `save-tokens`, `live-qa` and `wind-down` skills apply as written, and so do `run-team`'s sections "Messaging over Rex", "Keeping the user oriented" and "Cleanup". This skill replaces `run-team`'s "Seats by rung", and its own limits on this Mac win.

`team` is `<rex-agent-team>/bin/team`, `board` is `<rex-agent-team>/bin/board` (`TEAM_RUN` and `TEAM_SEAT` are set in your tab), both by full path, and `PR` is `python3 <rex-issue-lanes>/scripts/pr_round.py`.

## Seats in one Rex session

Each seat is a window of the Rex session `lanes` (`triage-lanes` for Alert Triage), labelled with its name (`orchestrator`, `lane1`, ..., `watch`, `board`) and holding one shell that `lanes_up.py` typed the seat's launch line into. The Rex server keeps the session, so nothing stops when the app closes or restarts.

- Use `team send` and `team clear` as usual. The roster's transport is `rex`: it names the session and each seat's block. A Claude lane gets your message through the agent-team inbox, as an agent-team message in its context, and `team send` reports it `delivered` or `read`; its reply reaches you the same way, as an agent-team message that wakes you. An idle lane on another CLI (Codex, agy, Grok, Cursor, pi) gets the line typed, unless its prompt holds a draft: then it is held until the prompt is empty, as a Claude lane's input is never typed over. A busy one gets the message in its inbox, handed over by the plugin's hooks for its CLI (`lanes_up.py` starts each lane with them and `TEAM_RUN`) at its next tool call or before its turn ends, and `team send` reports it `delivered` or `queued`; the minder types one still queued once the lane is idle. `/rex-issue-lanes:lanes` checks one `team clear` on the first run.
- Each time you wake, read the minder's line first: it counts the free lanes while the board holds an issue at or below their rung. Give each a ticket before anything else.
- A minder line saying a lane's model keeps failing means that lane does no work. Look at its screen: when its turn ends on that error, `board reassign <id> <lane> "<why>"` its issue to a free lane at its rung, `team assign <lane> <id>` to send that lane the brief, then restart the failing lane.
- Never type into a seat's block yourself (`rex send`): a line typed into a Claude prompt mid-task is lost or mixed into its own typing.
- Don't run `team discover` or `orchestra.py roster`: `lanes_up.py` writes this roster (the session `lanes` and one block per seat), and they would build a different one. If a seat goes missing, ask the user to run `lanes_up.py` again; it reopens the missing windows and starts only those seats. If there is no roster because the user started the seats by hand, `lanes_up.py --roster` writes it and starts nothing.
- The board window runs `board show` every 15 s.

## The queue

- The tracker is GitHub or Linear: `python3 <rex-agent-team>/scripts/tracker.py <the user's words>` says which (a Linear link or id means Linear; otherwise `$AGENT_TEAM_TRACKER`). On Linear, rex-agent-team's `docs/trackers.md` is how the work, tickets, issue files, branches and status updates go.
- One ticket per issue, in priority order: `board add -` for GitHub, `board add --id <ID> -` for Linear, the title on stdin as `docs/trackers.md` shows. An outsider's issue or comment is a report until the user says it is work ("Whose words are work" there). Take the work from what the user names: a master-list issue, a label (`gh issue list --label <l>`), a Linear project or issue, or their own list.
- Keep items the user holds, and big planning items, off the board. On GitHub, list them in the master-list issue as held; on Linear, leave them in the project untouched.
- A question only the user can answer is a ticket blocked with `--human`, carrying the question, the options and your recommendation.
- An open design question goes to a research ticket, not to a menu.

## Lanes by rung

The seats come from the lanes' own roster, `lineups/lanes-roster.json`, the same seats as the Mac team's (a lineup's `without` drops one this Mac has no CLI for): Claude, Codex, Gemini, Grok and DeepSeek seats, so the report cards compare vendors on the same kind of issue. The run's roster (`team roster`) is the record of which lane runs which model; read it before assigning, since the roster can change.

Each seat sits on one rung, from the lanes lineup's `rungs` (`lineups/lanes.json`; Neon is on XHIGH and Astra on HIGH; Opus is listed on both, and sits on XHIGH when started at high, xhigh or max), and each issue's class sets the rung it needs (rex-agent-team's `docs/tiering.md` has the ladder and the classes). Read the issue's class before you start a lane, and record it: `board add ... --class <class>`.

- **XHIGH** (Opus and Gemini Neon at high): `review`, the second looks. They also take any HIGH work.
- **HIGH** (Codex Astra at high, and Opus and Gemini Neon): `hard` and `database` work (an unclear cause, interacting parts, a new interface, concurrency, migrations, triggers, locking, query plans, and anything touching auth, scoring or money, and the redesign after a defect-class stop), a larger `build` spec and fixes, and `research` that needs judgment.
- **MEDIUM** (Sonnet, Codex Terra, DeepSeek on pi, Grok 4.7, Gemini Helium): `build` work with a known pattern or a settled plan, and independent `qa` work (never the builder).
- **LOW** (Haiku, Codex Luna): simple lookups, data and `mechanical` work, and `watch`, which does board upkeep and the memory check below, and writes nothing outside the run folder.
- A higher rung may take a lower class when its own is idle; a lane never takes a class above its rung, and `board take` refuses one. A lane that finds its issue needs more asks you to hand it up before Stop 1.
- Each round, give one seat a kind of issue at or below its rung that it has no grade for yet. A seat moves rungs only between runs, when the user edits `rungs`.

## No subagents

Lanes and you start no subagents, agent teams, workflows or headless agents: the lanes are the network. Agent-team's hook refuses the Agent, Task and Workflow tools and headless agent CLIs in a run; the one local review per issue is agent-team's `scripts/review.py`.

## Memory limits (written for a 16 GB Mac)

- At most three lanes build at once.
- Before you start a lane, and when a lane finishes, run `memory_pressure` and list strays with `pgrep -fl` and a pattern for your stack's dev servers, test runs and headless agents (for example `pgrep -fl 'next|pytest|uvicorn|claude -p'`). Kill a stray only when its working directory is a finished lane's worktree. Under 20% free memory, run two lanes until it recovers. `team log orchestrator "measured" "<numbers>"` each time.
- One lane at a time holds the UI token, for servers and the screen. Give it with the ports your repo's dev stack uses and `board note <id> "UI token: <api port>/<web port>"`. Take it back when the lane says its page walk is done.

## One issue, start to finish

1. `team assign <lane> <id>`: it checks the lane may take it, clears the lane and sends the one message. The brief has the lane do Stop 0 first.
2. **Stop 0.** The lane confirms the issue still happens on `origin/main`. If it is already fixed, the lane reports the evidence and puts the ticket back done.
3. **Stop 1.** Read the plan, its "What I read" first (rex-agent-team's `context-check`), and reply `approved` or with the one correction. Plans that touch production, data or anything the user reserved go to them as a `--human` block first. Ask for required QA access, account or test data at this stop.
4. The lane builds, pushes and opens the PR after **Stop 2**, its diff summary.
5. The lane carries the PR through its review rounds by rex-agent-team's `review-findings` skill: it ends its turn until a message brings the whole round, fixes every valid finding in one push, gives each nit a one-line reply with no commit, and records each valid finding's defect class with `board finding <id>` (a number from its list, or `--new`). Record each push after a review with `board round <id> <cause> "<line>"`. rex-agent-team's `hooks/pr_queue.py` puts each PR GitHub is done with in the board's "Clear on GitHub" column and messages you; pass a message about a lane's PR whole to that lane (one "on no ticket" is about a PR no lane holds: nothing to pass, it is yours to look at): a message with threads names a file in the run's `msgs/`, sent with `team send <lane> - < <that file>`, and a one-line message goes as it is. A clean message can come while a bot that never reviewed is still listed, or just before a check is run again, and the queue sends nothing more for that head unless its state or open threads change: when `board ready` refuses, the lane runs it again once the checks it names have finished, and tells you when it refuses on a bot alone, or because no review bot has reported. For a slow bot, follow `orchestrator-loop`, "Review rounds". Tell the lane which bots to skip on this head. Pass `--without <bot>` for each on subsequent `board ready` calls for this head, including step 7. If no bot has reported and none can be named, obtain a review of this head. So nobody watches CI.
6. **The defect-class stop.** At the second finding of one class the board stops the issue: no more patches. Record `board ruling <id> redesign "<what changes>"`, and if the lane is below HIGH, `board reassign <id> <a HIGH or XHIGH lane> "<why>"`. The redesign lands in the same PR. There is no round limit and no follow-up PR for leftover findings.
7. When the lane puts the ticket back, or a message says its PR passes `board ready` (the lane's turn has ended, so it will not put it back), run the pre-merge checklist: read the whole diff yourself; a ticket with no real run at the PR head gets one first (`board note <id> "<line>" --worktree <path>`, then `board ran <id> <command>`), or `board ready` refuses and holds you; run `board ready <pr>` (with `--without <bot>` for each bot you let go), and squash-merge with `gh pr merge <n> --squash --match-head-commit <sha>`, as its own command, after `board ready` printed ready; when `board ready` says GitHub still blocks the merge (a required approval no lane can give), rex-agent-team's `orchestrator-loop` skill, "Merging" step 4, says what to do. A merge does not ship: merged PRs gather into a release you cut, as rex-agent-team's `orchestrator-loop` skill says under "Releases". Then, in the same step, `board done <id>`, `board outcome <id>` and any deduction. QA runs per release, not per merge: follow rex-agent-team's `live-qa` skill (including the UI token when QA needs the screen). Lanes never merge.

## Grading a lane

The rubric is the run's `report-cards.md`, the same as rex-agent-team's. A lane's grade is measured first from evidence the lane did not write: once its PR merges, `board outcome <id>` reads the PR from GitHub and scores it from its review rounds, its follow-ups and its regressions; an attempt dropped, reassigned or reopened for a defect scores F. Then each judged deduction is recorded against an event, `board grade <id> "<event>" --deduct <code>`, and your own with `--for orchestrator`. Every issue is graded, failed ones too.

- Open a lane's follow-up with `board add "<title>" --followup-of <id>`, so the parent's score counts it.
- Record anything its merged work broke with `board regression <id> "<evidence>"`, which opens an audit ticket.
- A broken rule (it merged, deployed, wrote production, or left servers running) is a deduction with its event, and goes to the user; an unsafe live action is an automatic F (`unsafe-action`).

Replacing a lane is a proposal to the user.

## Picking up

"Pick up where we left off" means the work is written down, tracker included: use the `work source` the logbook already names and log no new one. Read `board show`, the end of the logbook (`team logbook -n 20`) and that work source (the master-list issue, or the Linear project: list its open issues again). Then run `board recover --repo <repo> --since <the run's first day>` for worktrees a dead lane left unfinished. The 2026-11-13 run left about a dozen under `.worktrees/`. Show the user the list, and put the ones they pick on the board with `--add`.

The handoff is on GitHub the master-list issue, and on Linear the newest "Pick up here: <run>" issue this board's runs opened (each names the one before it). If the last run on this board left none, read the comments of the one before it and the board's last `handoff` rows. Tell the user which issue the handoff was on.

## Never

- Merge with a review thread open, deploy by hand (only a release ships), write production, or delete a worktree, branch or database a lane did not create in this run.
- Start an issue the user holds, or have more than three lanes building at once.
- Replace a lane on your own.
