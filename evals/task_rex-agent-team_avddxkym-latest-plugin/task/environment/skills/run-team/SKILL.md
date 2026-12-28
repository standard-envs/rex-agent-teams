---
name: run-team
description: "[Mac] Use when orchestrating a team of coding agents in one Rex session that builds an epic's specs into merged PRs, one seat per spec: the run folder, the plugin's inbox messages and seats by rung, on top of the three skills every orchestrator reads."
---

# Run a team from specs to merged PRs

**Read three skills first:** `orchestrator-loop`, `report-cards` and `save-tokens`. They are the job, on any machine; this one is what is particular to a Mac.

You are the orchestrator. Seats are other agent sessions, each in a pane or tab of one Rex session and labelled by its seat (`agent1` to `agent12` when `orchestra.py` started them, or `opus1`, `sonnet2`, `codex1` in a session made by hand). With `--ssh` the session lives on another machine's Rex server, and every `team` call reaches it there. You hand one spec to one seat, approve its plan and its diff at two stops, and let CI and the review bots decide each PR. The user watches every seat and the files in the run folder. This is the second half of a team run; the first half is the `plan-epic` skill.

`board` and `team` are `<plugin>/bin/board` and `<plugin>/bin/team`, run by their full path. Outside a tab `orchestra.py` started (no `TEAM_RUN`), add `--run RUN_DIR`.

## The run folder

`orchestra.py up` (the `orchestra` skill) or `team.py team` creates it from `templates/team-run/`:

- The record is the run's store, reached only through `board` and `team`. With a `store.json` in the folder (the Mac's and the server's runs) it is the team's Postgres database, shared by its runs: the roster, board, comments, logbook, ledger and messages are rows, and the folder holds only the files below. Without one it is the folder's own `agents.json`, `tickets.jsonl` (with the views `board.md` and `board.html`), `logbook.md`, `ledger.jsonl` and `messages.jsonl`.
- The roster (`team roster`): `orchestra.py up` writes it when it starts the seats; `team discover --rex <session> --name <run>` writes it from a session you started by hand.
- `brief.md`: the lane rules every seat reads before every task, with the real paths filled in.
- The board: seats take and put tickets with `board`, and nobody edits the record or its views. The `orchestra` skill has the commands, and how the user's comments reach you.
- The logbook: one row per step, appended by every seat with `team log` and read with `team logbook`.
- `plans/`: each seat's plan (`<seat>-<spec>.md`) and diff summary (`<seat>-<spec>-diff.md`). Your ruling goes as the last line of the file.
- `team.toml`: step classes, the rung each one needs, who fills them, and `merge_by`.
- A group with its own skill folder (`skills/<group>/`, such as `skills/server-b/`) has its rungs, grading and rules there: load it first, and it wins where it is stricter than this skill.
- Report cards: `board cards`, also on the board. The run's `report-cards.md` is the rubric only. The ledger (`team ledger`, `team tally`) stays for pipeline rounds that are not tickets.

## Messaging over Rex

Rex has no agent messages, so this plugin brings its own: a message is a file in `RUN_DIR/inbox/<seat>/`, and the plugin's hooks hand it to the seat. Never type into another agent's terminal (`rex send`) to talk to it; a line typed into a Claude prompt mid-task is lost or mixed into its own typing.

**How a message arrives.**

| Seat | When it sees a message |
|---|---|
| Claude, idle | It wakes up: its inbox wait (an async Stop hook) checks every 0.5 s. |
| Claude, idle, without the plugin's hooks | `team send` types the line, then how to restart the seat. The minder types what is still queued, all in one message. |
| Claude, busy | At its next tool call (a PreToolUse hook) or next prompt. |
| Claude, waiting on a permission, question or plan prompt | Only after that prompt is answered. `team status` shows the seat `blocked`. |
| Codex, Antigravity (agy), Cursor, Grok, Pi, idle | `team send` types the line. |
| Codex, Antigravity (agy), Cursor, Grok, Pi, busy | An inbox message, taken at its next tool call or before its turn ends (`team_after.py`/`team_stop.py`). `team send` says `delivered`, or `queued: it takes it at its next tool call`. This needs the plugin's hooks for that CLI, with `TEAM_RUN` set, as every launcher starts a seat; the minder types a message still queued once the seat is idle. |

Headless `claude -p` and `codex exec` never receive messages. `--when-idle` and `--force` are still accepted: `--when-idle` only holds a message for a seat with an open prompt, and `--force` types into one (over cmux, only into an agy seat).

Seats must run Claude with this plugin's hooks and `TEAM_TRANSPORT=rex` set. `orchestra.py` starts every seat with `export TEAM_TRANSPORT=rex TEAM_SEAT=<tab> TEAM_RUN=<run>; claude --plugin-dir <plugin> ...`. A Claude running without the plugin gets each message typed while it is idle, with a line that says how to restart it. Until then it has no guard and no secret hiding, so have it restarted before it pushes: `/exit` in its pane, up-arrow to the launch line, add `--resume <session id>`. When the line reaches you, tell the user in that turn; until you are restarted no hook checks your merges, so run `board ready <pr>` before each one. The hooks do nothing in any session without those three variables.

**Sending.** `team send <seat> "<line>"` does the right thing per seat and says what happened:

- A Claude seat gets the message in its inbox. After a few seconds `team send` reads the message's state:
  - `delivered` or `read`: fine.
  - `queued` at a busy seat: fine; it takes it at its next step.
  - `queued` at an idle seat: exits 3 (it was sent; don't send it again). Its Claude has exited, its prompt holds a draft, or a prompt is waiting on a human. `team peek` it.
  - `typed, started` at an idle seat: its Claude runs without the plugin's hooks. Have it restarted.
  - `failed`: exits 1 with the reason.
- A message that went but could not be logged exits 4: it was sent, so don't send it again.
- A message to a busy orchestrator that is not Claude goes to its inbox, and its hooks hand it over at its next tool call or before its turn ends, so a report reaches it while it works. Only one to a seat with an open prompt waits (`held for orchestrator, blocked`): the minder sends it once the prompt is gone (with no minder running, it is refused).
- An idle seat on any other harness gets the line typed: pasted, then Enter as its own call, then its screen read again, with one more Enter over Rex or cmux when the line is still in its box. `(typed, but it still looks idle)` means `team peek` it; in the Mac run two typed tasks sat unsent for two hours.
- `team clear <seat>` types `/clear` (`/new` for Codex), because a slash command can't travel as a message. It refuses a busy seat and your own block; the Mac run typed `/clear` into the orchestrator's own prompt three times. Codex's `/new` and agy's `/clear` open a menu: `clear` presses Enter on it only when the row it wants is highlighted, and otherwise exits 1 `did not finish`, so `team peek` the seat.

**Without `team`.** The raw commands:

- `<plugin>/scripts/with-python <plugin>/scripts/inbox.py post RUN_DIR <seat> <from> "<text>"` queues a message, and `inbox.py list RUN_DIR <seat>` shows a seat's messages with their state (queued, delivered, read). `team inbox [seat]` prints counts per seat, or one seat's latest messages.
- `rex capture -s <block> -b <block> --trim` reads a seat's screen (`team peek`), and `rex block call -s <block> -b <block> program_status` shows what its Claude reports: working, idle or blocked.

**Your replies arrive the same way.** A seat's message wakes you, so never poll and never sleep-wait. Send the work, end your turn, and read replies as they come. Use `team status`, `team inbox` or `team peek` only when a seat has been silent for a long time.

The minder posts you one line when a seat or ticket is newly on it, never when it only loses names: free seats while the board holds a ticket at or below their rung, idle seats with nothing on the board at their rung (a seat whose own ticket is in review is left out), taken tickets quiet on the board (no event for `$BOARD_QUIET_MIN` minutes, 20 by default, and no `board bg` or `board ran --bg` job of their own still running), and messages held over 10 minutes for a seat with an open prompt. A line naming a late message, or a free seat that may take a ticket the last line with a free seat did not offer, comes at once; every other line comes at most every ten minutes. A seat counts as busy from `team assign` on.

**Before the first task,** `team send <seat> "ping, answer only (read nothing now; your ticket comes in a fresh session): run <plugin>/bin/team send orchestrator pong --from <seat> --run <RUN_DIR>"` to every seat: one told only to reply looks for a way. Each send must say `delivered` (a Claude seat) or `typed, started` (any other), and each seat must answer. A seat that doesn't is fixed before it gets work.

Anything longer than a line goes in a file under `plans/`, and the line names it. `team send` saves text with a newline or over 600 characters to a file itself: a Claude seat on Rex gets it whole with the file's path up to 4,000 characters, and any other seat gets the path. A plan still goes in a file under `plans/`.

## Seats by rung

Every seat sits on one rung, named in the lineup's `rungs` key; Neon is on XHIGH and Astra on HIGH. Opus is listed on both, and its launch effort picks (high, xhigh or max is XHIGH). `docs/tiering.md` has the ladder, and `team.toml` has the step classes (research, mechanical, trace, build, hard, database, review, qa, ruling) and the rung each needs. Assign a ticket to a seat on its class's rung, then by that seat's card for the class. A higher-rung seat may take a ticket when its own rung is busy; a lower one never does, and `board take` refuses it. Hand it over with `team assign <seat> <ticket>`.

Keep as many seats busy as the machine allows. Measure cores, load and memory at the start and before adding seats, and log the numbers.

## Keeping the user oriented

- Start every status reply with the board's address (the live board's URL on the Mac is `jq -r '"http://\(.board_bind // "127.0.0.1"):\(.board_port // 8897)/"' "$TEAM_RUN/lineup.json"`; a run on files has `board.html` in the run folder), then what changed. In the Mac run the user asked "where is the current board?" and "is anyone doing anything?".
- The board shows each seat's ticket, its last note and its age, and flags a quiet seat. Free seats show as free, so an idle team is visible. Read it instead of asking seats for status.
- A design question or a vague ticket becomes a research ticket (orchestrator-loop). A question the architecture already established answers is decided, not asked: the seat takes the common-sense pick along those patterns, writes it on the ticket (`board note <id> "decided: <question>; options; picked <x> because <why>"`) and on its Linear issue as a comment when it has one, and keeps working; the user reverses it there if they want. Only an action that needs the user's yes, or a sign-in or permission nobody here has, is a ticket put to waiting (`board block <id> "<question; options; my recommendation>" --human`).
- The user's comments on tickets arrive as `[from <seat>] <Name> commented on <id> ...` messages (`$AGENT_TEAM_HUMAN` sets the name and seat; unset, `[from user] The user commented on ...`), to you or to the seat holding the ticket. A comment is their instruction for that ticket; act on the ones sent to you, and read `board comments <id>` for the whole text.
- Keep the run's "Pick up here" issue in the project current (the `wind-down` skill), so nothing is lost if the session is cut off.

## No subagents, for you either

The team is the network. Never start a subagent, workflow, agent team or headless agent CLI, in your own session or by approving a plan that names one. A second look is a review step on another seat. In a team run the plugin's hook refuses Agent, Task and Workflow, and headless `claude -p`, `codex exec` and the other seats' CLIs, except the one local review per ticket.

## Cleanup

A seat that finishes stops its servers, and nothing it started keeps running; leftover worktree processes ate memory and CPU in the Mac run. You own the list of what is still up (the `wind-down` skill). A seat removes its own worktree only after its PR merges.

## Never

- Merge `main` into a branch: rebase onto `origin/main`.
- Deploy by hand (the app ships only by a release the orchestrator cuts, `orchestrator-loop`), delete what a seat did not create, or read `.env`.
- Replace a seat on your own: a replacement is a proposal to the user.
- Keep a rule you set during a run only in the run folder. A rule that should last goes in the handoff (the `wind-down` skill).
