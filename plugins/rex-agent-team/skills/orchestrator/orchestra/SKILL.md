---
name: orchestra
description: "[Mac] Use when starting, restarting or restoring a mixed team of coding agents (Claude, Codex, Antigravity, Cursor) as panes of one Rex tab on this Mac (or on another machine's Rex server) with orchestra.py, when seats take and put tickets on the run's board, when grading seats for report cards, or when worktrees from a session that died need to be found and taken over."
---

# Orchestra: the team on this Mac, its board and its report cards

`orchestra.py up` starts the team on this Mac. Each agent is a pane of one Rex tab, which has the session's name: a block labelled with the seat's name, holding one shell, with the seat's start line typed into it. Closing the tab ends every seat; close a seat's pane to end only that one. Rex has no agent messages, so a Claude seat gets its messages through the run's inbox, which this plugin's hooks hand over (every start line exports `TEAM_TRANSPORT=rex` for them, and a `claude` command gets `--plugin-dir <plugin>` so the hooks load); other seats get their messages typed. The board (`board.py`) is the run's source of truth for who has what: seats take a ticket, post notes as they go, and put it back.

`O` is `python3 <plugin>/scripts/orchestra.py`, and `board` and `team` are `<plugin>/bin/board` and `<plugin>/bin/team`, run by their full path. In a pane that `O up` started, `TEAM_SEAT` and `TEAM_RUN` are set, so `board` and `team` need no `--seat` or `--run`.

## Start the team

The lineup is a file the user names. Each machine has its own roster of models. `lineups/mac-roster.json` is this Mac's: the orchestrator on Opus at high effort, then Opus, Sonnet, Haiku, Codex (Astra, Terra, Luna), Antigravity (Helium), Cursor (Grok 4.7 High), Antigravity (Neon) and pi (DeepSeek V4.1 Flash at max). The server's is `lineups/server-roster.json` and the issue lanes' is issue-lanes' `lineups/lanes-roster.json`; read them for their seats. A change to one roster changes only that machine. Each machine has a small lineup that points at its roster: `lineups/mac.json` (this Mac, seats `agent1`...), `lineups/server.json` (the server) and issue-lanes' `lanes.json` (issue lanes on a Mac, seats `lane1`..., plus `watch`). A lineup's `without` leaves a seat out and `extra` adds a tab. Each machine starts its team with `launch/mac`, `launch/lanes` or `launch/server`. Never pick a lineup the user did not name. The one default is theirs: `/rex-agent-team:orchestra` with no lineup named starts `lineups/mac.json` and says so in one line.

1. `O up --lineup <lineup> --runs-root <runs root> --dir <repo> --dry-run`: check the run folder and the commands.
2. `O up --lineup <lineup> --runs-root <runs root> --dir <repo>`. It prints RUN_DIR first, then each seat with its model and block, then the board URL. It asks the Rex app to open that URL in the browser; the app refuses while its Remote Control is off, and `up` says so, so give the user the URL. Exit 1 names a missing tab.
3. In the orchestrator pane, the user starts the work loosely (`/rex-agent-team:start-team picking up where we left off`, or an issue). That pane's `TEAM_RUN` is the run.

Run it again whenever a seat is missing: it adds only what the session lacks, matched by label, and leaves live seats alone. A CLI that exits leaves its pane at a shell; up-arrow and Enter start it again. Rex never reuses an id, so the roster's block ids stay right as long as the panes stay open; a pane closed and opened again by hand has a new block, and `O roster --run RUN_DIR` rereads them. If the whole session was closed, `O up` starts a new run unless you name the old one with `--run`.

The session is `Mac Orchestra` by default. A lineup may name its own with `workspace` (the session's label). `Orchestra` is the Linux server's view on this Mac (`launch/server-from-mac`); never add tabs to it.

`lineups/mac.json` names a Postgres `store` (`postgresql:///rex_agent_team`, made once with `launch/mac --setup-db`), so the Mac's runs keep their record in that database, as the server's do, and the board is the live page at `http://127.0.0.1:8897/`. The team's first Postgres run starts empty: an older file run's tickets and handoffs stay in its folder, so read them there. A session still open on an older file run stays on files, with a note, until the user closes it. `docs/mac.md` has the details.

## Another machine

A lineup with `ssh: <host>` (or `O up --ssh <host>`) puts every seat on that machine's Rex server (set up once with `rex server install ssh://<host>`). Every Rex call goes to it (`rex -S <host>`), so the session, its shells and the CLIs run there and outlive any client, and the Rex app on this Mac shows the session like a local one. The seats' inboxes are files in the run folder there, so the orchestrator runs there too.

- Run `O up` from this Mac. It makes the session on the host, adds the panes, and types each seat's start line into its shell; each pane starts in `--dir` on the host.
- The run folder lives on the host. `O up` runs this same script there over ssh, so the host must keep the plugins checkout at the same path, and `<host>` must work both as an ssh host and as a Rex host.
- Run `team` and `board` on the host, where the run folder is. They work on this Mac too only when both machines share that folder; `team` refuses a message the seat could not read.
- A new run there is named `<yyyy-mm-dd-hhmmss>-<host>`, so two machines filing into one synced folder never pick the same name.
- The board tab runs `board show` on the host every 15 s; no page opens on this Mac.
- A CLI missing from the host's login PATH is only a warning, because the panes' interactive shells also read `.zshrc`.
- issue-lanes' `lanes` lineup is the worked example.

## Messages per harness

`team send <tab> "<line>"` picks the way per harness:

| Seat | How a message reaches it |
|---|---|
| claude | a file in the run's inbox, any time; the seat's hooks hand it over: an idle seat wakes, a busy one gets it at its next step. An idle one without the hooks gets it typed |
| codex, agy, cursor-agent, grok, pi | typed when idle; a busy one gets a file in the run's inbox, handed over with its next tool result or before its turn ends (`team_after.py`, `team_stop.py`) |

Rex has no agent messages, so an idle seat that is not Claude is typed to, as on the server. Their busy shapes in `team.py` were captured live. Cursor's agent keeps the last prompt in its input, so `team` sends Ctrl-U before typing to it. Every seat replies with `team send orchestrator "<line>"`, which reaches the orchestrator as a message from that seat (`team` signs it with `TEAM_SEAT`).

## The board

The record is the run's store, written only by `board` under a lock. With a `RUN_DIR/store.json` (the Mac's and the server's runs) it is the team's Postgres database, shared by its runs, and the board is served live, drawn from the database on every load. Without one it is `RUN_DIR/tickets.jsonl`, one event per line, and `board.md` and `board.html` are rebuilt on every change. Either way the live page reloads every 10 s, the `board` tab prints the board every 15 s, and nobody edits the record or the views.

Seats, one ticket at a time:

- `board take`: the first ready ticket (or `board take <id>`). It prints the spec, branch, worktree and the ticket's earlier notes. A ticket that also needs an outside PR (`#1234`) is taken only by name, once that PR merged: `board take <id> --outside-merged`.
- `board note <id> "<what changed>" [--branch B] [--worktree PATH] [--pr N]`: at every step, and at least every 15 minutes. A seat with no event on its ticket for 20 minutes shows as quiet.
- `board put <id> --pr N`: the PR is up and its checks are green. `--done` when there is no PR.
- `board drop <id> "<why>"`: stop without finishing; the branch and worktree stay on the ticket.
- `board block <id> "<why>" [--human]`: blocked, or a question for the user.
- `board add "<title>"`: new work found along the way. Put it on the board; don't start it.

The orchestrator:

- fills the board: `board import-epic <spec folder>` (one ticket per spec, `needs` resolved) or `board add "<title>" --spec PATH --needs IDS --prio N`;
- closes merged work with `board done <id>`, which makes the tickets that need it ready;
- records every merged PR with `board outcome <id>`, and grades every finished ticket, part by part, with `board grade <id>`;
- hands a free seat its ticket with `team assign <seat> <id>`, and reads the board rather than asking seats for status.

## Comments

On a live board (a Postgres run) the user comments on any ticket from its box. The comment is saved first, then sent to one seat: the one that has the ticket taken, the owner of a ticket in review, otherwise the orchestrator. It arrives as `[from user] The user commented on T12 (<title>): <the comment, cut at 300 characters> · all of it: board.py comments T12` (that is `board comments T12`), and it is the user's instruction for that ticket. `board take` shows a ticket's last 10 comments, `board comments <id>` prints them all, and `board comment <id> "<text>"` records one from a terminal without messaging anyone.

## Report cards

`board cards` prints them, and the board shows them on top: per seat and per model, tickets taken, put, done, dropped, blocked, PRs merged, their mean review rounds, follow-ups and regressions, the mean grade and the median minutes from take to put, then one line per PR with its rounds and their causes. The letters come from points, never typed: what each merged PR and failed attempt measured, and what the orchestrator took off or gave back; the `report-cards` skill has the scoring and the response to a regression. A grade goes to the seat that put the ticket back and to the model it ran then, so swapping a tab's model starts a fresh score for the new model. Replacing a seat is a proposal to the user.

## After a session dies

`board recover --repo <repo> --since <date>` lists every worktree with unfinished work: uncommitted changes, or commits with no merged or closed PR. For each one it shows the branch, the PR, the last commit, and the last Claude session whose cwd was inside it ("ended there" means the session was still in that worktree when it stopped), with the command that resumes it. `--add` puts a `Take over <branch>` ticket on the board for each, at prio 0.

A seat that takes one over goes to that worktree and reads its `git status` and `git log origin/main..` first. It reads the old session's last steps only if those leave the state unclear. Resuming the old session itself (`claude --resume`) is the user's call: it reloads that seat's whole context.

A seat's own session is resumed in its own pane: up-arrow to the launch line, and add `--resume <session id>`. The `claude --resume` command `board recover` prints, run in another shell, opens it for reading only: no seat, no messages, no guard.

## Never

- Start a lineup the user did not name (`lineups/mac.json` from `/rex-agent-team:orchestra` with none named is their default), or add tabs to a session you did not start.
- Edit the record (`tickets.jsonl`, or the database's tables) or the board views by hand.
- Close the session: that ends every seat. The user does it.
