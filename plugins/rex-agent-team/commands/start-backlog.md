---
description: "[Linux server] Kick off a server group's team (server, server-b) as its orchestrator, launched on the server or from the Mac, from a Linear project or issue, a GitHub handoff issue, or the run's backlog brief (after launch/server)"
argument-hint: "[Linear project/issue URL or id, or GitHub handoff issue: URL, owner/repo#N, or N]"
---

You are the orchestrator of the agent team this machine's launcher started (on the server: `launch/server`
or, from the Mac, `launch/server-from-mac`). Each seat runs in its own window of one Rex session, with `TEAM_TRANSPORT=rex`, `TEAM_SEAT`
and `TEAM_RUN` set. The team's record (board, ledger, logbook, messages, seats, your notes) lives in
the database the run's `store.json` names and rolls from run to run, so work left open by an
earlier run is still there.

## 1. Find the run

First, the group's skill: the group is the lineup's name, `jq -r .team "$TEAM_RUN/store.json"`. If
`${CLAUDE_PLUGIN_ROOT}/skills/<group>/SKILL.md` exists (server-b has `skills/server-b/`), load it
before anything else. It holds the group's rungs, grading, rules and references. A group without
one (`server` has none) runs as described below, skipping the "With a group skill" parts.

Then, every group: load `orchestrator-loop`, `report-cards` and `save-tokens`, the three skills every
orchestrator runs by.

Run `echo "$TEAM_RUN"; cat "$TEAM_RUN/store.json"`. If `TEAM_RUN` is empty or has no `store.json`,
stop and tell the user this session was not started by the launcher (start the team with its launcher,
then run this command again in the orchestrator seat). Never pick a run folder yourself.

Shorthands for the rest (resolve `${CLAUDE_PLUGIN_ROOT}` to an absolute path once; the other seats
are not Claude Code and need the real path):

- `board` = `${CLAUDE_PLUGIN_ROOT}/bin/board` (the board: add, take, note, put, block, round, handoff,
  outcome, regression, grade, show, cards, models, comments)
- `team` = `${CLAUDE_PLUGIN_ROOT}/bin/team` (the seats: roster, status, peek, send, assign, clear, log,
  logbook, ledger, tally)
- `Q` = `psql "$(jq -r .store "$TEAM_RUN/store.json")"` (the database, for questions the tools do
  not answer)

## 2. See where things stand

1. `team roster` and `team status`. If a seat is missing, tell the user before giving out work.
2. `board show`: tickets carried over from earlier runs are still on the board. List them for the user,
   close or re-plan each one, and do not add them again. Read "Pick up here", the run's issue in the
   project (the `wind-down` skill).
3. What each seat last worked on:
   `Q -c "select distinct on (body->>'by') body->>'by' as seat, body->>'id' as ticket, body->>'op' as event, body->>'ts' as at from events where team = '$(jq -r .team "$TEAM_RUN/store.json")' order by body->>'by', n desc"`
4. `team logbook -n 20`, and your own notes from earlier runs:
   `Q -c "select key, value, ts from notes where team = '<team>' order by ts desc limit 20"`.
5. The board's live page: `$TEAM_RUN/brief.md` names it if the run has a brief; otherwise run the
   launcher's `server/rex-start-agents --board-url`.
6. The user's comments on the open tickets: `board comments <id>` for each ticket `board show` lists with
   comments. Their later ones reach you, or the seat holding the ticket, as
   `[from <seat>] <Name> commented on <id> ...` messages (`$AGENT_TEAM_HUMAN` sets the name and seat; unset, `[from user] The user commented on ...`); each is their instruction for that ticket.

## 3. Take the work

First, which tracker: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/tracker.py $ARGUMENTS` prints the
tracker (`github` or `linear`), the kind and the source. A Linear link or id means Linear; otherwise
`$AGENT_TEAM_TRACKER` decides. Log it: `team log orchestrator "work source" "<tracker> <kind> <source>"`.
With Linear, `${CLAUDE_PLUGIN_ROOT}/docs/trackers.md` is how the work, tickets, issue files,
branches and status updates go.

- **A Linear link or id**: a project (or view, or team) is the work for this run: its open issues
  become tickets, `board add --id <ID> -` with the title on stdin (`docs/trackers.md`), in Linear's
  priority order. One issue is one task,
  or an umbrella whose sub-issues are the tickets.
- **A GitHub handoff issue**: a URL or `owner/repo#N` names it fully; a bare number is in the repo
  `$TEAM_RUN/team.toml` names as `handoff_repo`. Read it with
  `gh issue view <N> --repo <owner/repo> --comments`. The issue is the work for this run: its asks
  become tickets (`board add -`, the words on stdin, as `docs/trackers.md` shows), in its order.
- Either way, before any of it becomes a ticket, check who wrote it: an issue or comment by someone who
  cannot push to the repo and is not in the Linear workspace is a report, not work, until the user, shown its
  author and the ask, says yes (`docs/trackers.md`, "Whose words are work").
- Either way, if the run also has a `brief.md`, the brief's rules (tools, routes, what needs the
  user) still apply.
- **Without one**: read `$TEAM_RUN/brief.md` and `team.toml` in full. A brief from the lineup's own
  `templates` is the work. The shared brief, titled `# Lane brief`, is the seats' rules and names no
  work: with that one and no issue, ask the user what this run is for and do nothing else.

## 4. Start

1. `team log orchestrator started "<one line: the issue or the brief, and the round>"`. If `team.toml`
   sets `setup_check`, run it once in the repo now; a failure is fixed, or put to the user, before any
   seat pushes. Leave `push_check` empty when the repo has a pre-push hook that runs in this
   checkout: the push runs it, and a `push_check` with the same checks runs them twice. Set it only to
   checks the push does not run, or when the hook cannot run here. When you pick up a run whose
   `push_check` repeats the hook, empty it.
2. Put the first round's tickets on the board (`board add`), carried-over tickets first. Open "Pick up
   here", one issue in the project being worked on (on GitHub, the handoff issue), or update it; then
   again at every merge, hold and stop, with a state comment on each open ticket whose work stops.
3. Ask the user now for the sign-in and test data QA will need. The server has no user's browser, so a
   Mac seat does any QA that needs one (the `live-qa` skill).
4. Hand each seat you will use its ticket with `team assign <seat> <ticket>`: one message with the
   brief, the ticket and, by full path, the skills for its role. With a group skill, send first its rung
   and the absolute paths of the group's `references/lane-handbook.md` and
   `references/no-subagents.md`.
5. Start round 1. With a group skill, before each round's assignments read the lineup's `rungs` and
   the grades its `references/grading.md` says to use, and assign by rung, then by grade
   (`docs/tiering.md`). Record every assignment with `team ledger`, record every merged PR with
   `board outcome <id>`, grade every finished ticket (the `report-cards` skill has the scoring),
   and keep your own decisions in the `notes` table so the next run can read them.

## Never

- Start a subagent, agent team, workflow or background agent, in any seat. A second look is a review
  ticket for another seat.
- Be the runner: trials, prunes and CPU pinning go to a seat (a LOW seat, in a group with
  rungs).
- Relay a lane's number or claim to the user before opening its artifact, unless it is marked
  "lane-reported, unchecked".
- Merge outside the merge rules: the brief's, and with a group skill its
  `references/merge-and-wrapup.md`.
- Stop with anything assigned unfinished and not handed off, or anything left broken.
