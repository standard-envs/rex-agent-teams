# rex-agent-team

When you put several coding agents on one change (a few Claude Code sessions, a couple of Codex ones, Gemini, Cursor), the hard part is keeping track: who is on which piece, which PR is waiting on review, what a crashed session left half done, which model is actually doing good work. rex-agent-team gives that team a shape. One agent is the orchestrator, every other agent is a seat with a known model, and they all share a board of tickets, a message channel and a logbook.

It runs in four setups:

| Setup | Where the seats run | What a seat is | Start it with |
|---|---|---|---|
| Mac | your Mac | a pane of one Rex tab; the session and tab are both named `Mac Orchestra`, or what `--workspace` says | `launch/mac` |
| Linux server | a Linux machine's Rex server, viewed in the Mac's Rex app | a window of one Rex session, `server` | `launch/server`, `launch/server-from-mac` |
| Issue lanes | your Mac | a window of one Rex session, `lanes` | `launch/lanes` (with the rex-issue-lanes plugin) |
| Cloud lane | a VM in Docker's cloud, viewed in the Mac's Rex app | a pane of one Rex tab, named after the lane | `./lane up` ([cloud lanes](docker-sandbox-environments/README.md)) |

For the sandbox service, `docker-sandbox-environments/build stage <dir>` prepares `se.toml` and an image context using the Ubuntu base from `./build-portable`. It leaves a nonempty target directory unchanged and runs no image build. It stages the set values of `LANE_SETUP`, `LANE_REVIEW`, `LANE_WITHOUT` and `LANE_RTK`, takes every file in `rosters/` and your scripts in `local/bin/`, and leaves out the rest of `local/`. Set `LANE_ROSTER` to name one of those rosters in the setup's start command, as `LANE_ROSTER=b lane-start …`; without it the lane starts roster A. Set `LANE_REPO` to include a repository in the manifest. Set `LANE_TAILNET` to request a tailnet in the manifest. Set `LANE_MCP` to name its MCP servers. Set `LANE_WORKFLOW` or `LANE_WORKFLOW_ID` to resolve the workflow to its UUID with `LANE_WORKFLOW_URL` and `LANE_WORKFLOW_KEY` from `.env`, and write `ENV SE_WORKFLOW_ID=<uuid>` into the staged `lane.dockerfile`; the key never enters the stage, an unresolved name fails the stage, and unset falls back to the setup's workflow.

With `SE_NAME` and `SE_REPO` set, `lane-start` links a service clone with a `.git` directory under `~/workspace` if that path is free. Set `SE_BRANCH` to start on a branch of `origin`. A fresh clone checks out that branch. For an existing clone, `lane-repo` reuses the checkout holding the branch or creates a linked worktree under `.worktrees/`. It pulls that branch from `origin` with `--ff-only` before setup, leaving edits on other branches in place. A missing branch or a tag alone stops startup. Without `SE_BRANCH`, a new clone uses the default branch and an existing checkout pulls its configured upstream with `--ff-only`.

Of the service's `SE_*` variables, `lane-start` saves only `SE_NAME`, `SE_REPO`, `SE_BRANCH`, `SE_WORKFLOW_ID`, `SE_WORKFLOW_URL` and the stand-in `SE_WORKFLOW_KEY` in `~/.lane-env`, and adds `SE_WORKFLOW_LANE`, the lane's name. The run and seat in a trace come from each seat's launch line. It removes `SE_PROMPT` from the environment before starting the team. After a successful launch, it makes one attempt to send a nonempty prompt to the orchestrator on standard input and reports the result. The send waits up to 60 seconds for the orchestrator's input box. A prompt that starts with `/` is typed into its pane as written, so its CLI runs the command; any other prompt arrives as a message `[from launcher]`. The `se-on-warning` hook forwards the service's expiry notice to the active run. Both scripts treat an unconfirmed or unlogged send as successful.

With `SE_NAME` set, `lane-start` reports the board's computed port as **Board** to the local sandbox relay. Startup continues if that request fails.

On finish, `lane-pack` includes a board dump when `SE_NAME` is set and saves unpushed work from workspace clones. A failed board dump, checkout save, trace listing or archive command makes the service finish fail so it can retry.

One more team, Alert Triage, is the issue-lanes engine with its own lineup (`launch/alert-triage`).

The deeper setup pages are [docs/mac.md](docs/mac.md), [docs/server.md](docs/server.md) and [cloud lanes](docker-sandbox-environments/README.md).

The [application architecture guide](../../docs/architecture.md#explore-the-application) links the interactive diagram, runtime map and shared Python dependency explorer.

## How it works

1. **A launcher starts the seats.** It reads a lineup (which seats, which session, where the record lives) and a roster (which model and command each seat runs). It types each seat's start line and nothing else. Run again, it starts only the seats that are missing and leaves running ones alone, so the same command also brings a team back.
2. **You kick off the orchestrator.** In the `orchestrator` seat you type a slash command with what you want done. The orchestrator turns it into tickets, hands them out by model, approves plans and diffs, and grades what comes back.
3. **Seats work through the board.** A seat takes a ticket, writes a plan and waits for approval, builds in its own worktree, opens a PR and puts the ticket back for review. `board.py` and `team.py` know which seat and run they are in from `TEAM_SEAT` and `TEAM_RUN`, which the launcher sets in every seat.
4. **The record stays.** The board, comments, logbook, ledger and messages live in Postgres and roll from run to run. Without Postgres they live in the run folder as files. Either way a restart loses nothing but the agents' conversations, and those are saved by each CLI: every session a seat starts, clears or restarts is recorded (the `sessions` table, or `sessions.jsonl` in the run folder), so each saved log can be matched to its seat.

## Before you run it

The shipped rosters start every agent CLI with its permission prompts off:

- `claude --dangerously-skip-permissions`
- `codex --dangerously-bypass-approvals-and-sandbox`
- `agy --dangerously-skip-permissions`
- `cursor-agent --yolo`

Each seat's `command` in the roster is yours to edit. The agents run with your own credentials (your CLI logins, your `gh` token, your git identity) in the repo you start them in.

## Requirements

| What | Mac and issue lanes | Linux server |
|---|---|---|
| OS and terminal | macOS with the [Rex](https://superlogical.com/rex) app and `rex` on your PATH | Debian or Ubuntu running Rex's server (`rex server install ssh://server`), with `rex` on a non-interactive ssh PATH or in `~/.local/bin` |
| Python | `python3` 3.14 or newer on your PATH (the macOS system Python is too old) | `python3` 3.14 or newer on the PATH |
| Record | Homebrew `postgresql@18` and `psql` for every Mac lineup (issue lanes and alert triage too), or [files](docs/mac.md#running-on-files-instead) | Postgres, installed by `launch/server --setup-db` (needs `sudo` and `apt-get`) |
| Board | served on 127.0.0.1; issue lanes serve theirs on the tailnet when Tailscale runs | Tailscale, since the board is served on the tailnet only |
| Other tools | `git`, `gh` (logged in), `rg` (ripgrep) | `git`, `gh`, `rg`, `jq`, `lsof` (to see the servers a seat left up), `zsh` at `/usr/bin/zsh`; `ssh` from the Mac for the Mac view |
| Agent CLIs | whichever the roster names: `claude`, `codex`, `agy`, `cursor-agent`, `pi` | the same |

The scripts use only the Python standard library. Postgres is reached through `psql`. The Mac and lanes launchers refuse to start when a roster names a CLI that is not on your PATH; [drop it from the lineup](#drop-a-cli-you-dont-have) first.

## Install

In Claude Code:

```
/plugin marketplace add <path to your clone>
/plugin install rex-agent-team@rex-agent-teams
/plugin install rex-issue-lanes@rex-agent-teams
```

The marketplace is your clone of this repo. Installing them gives you the slash commands (`/rex-agent-team:start-team`, `/rex-agent-team:start-backlog`, `/rex-agent-team:plan-epic`, `/rex-agent-team:orchestra`, `/rex-issue-lanes:lanes`, `/rex-issue-lanes:start-team`). Install them on every machine whose orchestrator you will talk to, the server included.

A Mac seat does not need the install: the launcher adds `--plugin-dir <this plugin>` to every `claude` seat, so the slash commands and the message hooks load from the clone. The lanes orchestrator needs `rex-issue-lanes` installed.

The launchers are plain scripts. Run them from the clone:

```
cd <path to your clone>/plugins/rex-agent-team
```

Every command below runs from that folder. The installed copy works too (Claude Code keeps it under `~/.claude/plugins/cache/rex-agent-teams/rex-agent-team/<version>/`), and `launch/lanes` finds issue-lanes in either layout. Set `ISSUE_LANES_DIR` or `AGENT_TEAM_DIR` to point one plugin at the other by hand.

## Quick start

The commands below run from this plugin's folder in your clone: `cd rex-agent-teams/plugins/rex-agent-team`.

### Mac

In a terminal on the Mac:

```
launch/mac --setup-db                     # once: the Postgres database (see docs/mac.md, or run on files)
launch/mac --dry-run ~/Projects/my-repo   # the run, each seat's command and the board URL; starts nothing
launch/mac ~/Projects/my-repo             # start, or top up a running team
```

The argument is the repo every seat starts in (default: the current directory). `--workspace <lane>` names the Rex session and its one tab after the lane. A new run is `<yyyy-mm-dd-hhmmss>-<team>`, from the time it starts, `<team>` being the lineup's `lineup` name (`mac` here, a lane's own name in a lane), and the board's title names it. The tab has the `orchestrator` pane on the left and the agents' panes in columns beside it; the board page is `http://127.0.0.1:8897/`, opened in your browser with `rex open` when the app's Remote Control allows it. Pick the session in the Rex app. In the orchestrator pane:

```
/rex-agent-team:start-team meet your team
```

or `here's an issue: <url>`, a note's path, or `pick up where we left off`. `/rex-agent-team:orchestra ~/Projects/my-repo` starts the same team from inside Claude Code.

### A second Mac team (MacB)

`lineups/mac-b.json` is a second Mac team that runs beside the first: the same roster, its own `Mac B` session, its own database (`rex_agent_team_b`) and a board on `http://127.0.0.1:8895/`. Point `launch/mac` at it:

```
AGENT_TEAM_MAC_LINEUP=lineups/mac-b.json launch/mac --setup-db                     # once: its database
AGENT_TEAM_MAC_LINEUP=lineups/mac-b.json launch/mac --dry-run ~/Projects/my-repo
AGENT_TEAM_MAC_LINEUP=lineups/mac-b.json launch/mac ~/Projects/my-repo
```

Then `/rex-agent-team:start-team` in its orchestrator pane, as above. Without the variable, `launch/mac` starts or tops up the first team. A run is matched to its team by workspace and each team keeps its own database, so the two never pick up each other's run or tickets.

### Linux server, viewed from the Mac

On the server, once, with the clone at `~/Projects/rex-agent-teams` and Rex's server installed (`rex server install ssh://server --label server` from the Mac):

```
launch/server --setup-db                      # Postgres cluster on port 5433, database and schema
launch/server --dry-run ~/Projects/my-repo    # new run or reconnect, the board URL, each seat
```

On the Mac, in a terminal:

```
launch/server-from-mac --check                          # tests the ssh route; starts nothing
launch/server-from-mac --directory ~/Projects/my-repo   # a path on the server
```

`--check` tests the ssh route and the Rex host and starts nothing on either machine. The second command has the server start or reconnect its seats, all windows of one Rex session `server` on the server's Rex server, then asks the Mac's Rex app to show that session and opens the board. The Mac reaches the server as the ssh host `server` (add a `Host server` entry to `~/.ssh/config`, with key login) and as the Rex host of the same name, and expects the clone at `~/Projects/rex-agent-teams` there. Change either in `lineups/server.json` (`ssh_host`, `host_repo`). Showing the session and opening the board need the app's Remote Control; without it the script prints the session to pick and the board URL. On the server itself, `launch/server ~/Projects/my-repo` starts the same session.

In the orchestrator tab: `/rex-agent-team:start-backlog` to work a `brief.md` the lineup's `templates` supplies, `/rex-agent-team:start-backlog <Linear project URL>` to work a Linear project, or `/rex-agent-team:start-backlog <issue URL>` to work a GitHub issue. Details in [docs/server.md](docs/server.md); trackers in [docs/trackers.md](docs/trackers.md).

### Issue lanes

In a terminal on the Mac:

```
launch/lanes --dry-run --dir ~/Projects/my-repo
launch/lanes --dir ~/Projects/my-repo
```

`--dir` defaults to the current directory. You get the Rex session `lanes`. In its orchestrator tab: `/rex-issue-lanes:start-team work the bugs label` (or a master-list issue URL, or `pick up where we left off`). See [../rex-issue-lanes/README.md](../rex-issue-lanes/README.md).

### Alert triage

Write the "The job" section of `templates/alert-triage/brief.md` first: what the team does each round, what counts as done, and what it never touches. Until you do, the seats ask the orchestrator before starting anything. Then, in a terminal on the Mac:

```
launch/alert-triage --dry-run --dir ~/Projects/my-repo
launch/alert-triage --dir ~/Projects/my-repo
```

It opens the Rex session `triage-lanes`: `orchestrator`, `opus`, `sonnet`, `haiku`, `astra`, `terra`, `luna`, `deepseek`, `grok` and `board`. Its own session name lets it run beside the issue lanes on the same Mac, and its board uses port 8898. Its seats and models are listed in `lineups/alert-triage.json` itself, so the rosters do not affect it.

In its orchestrator tab, name the lineup when you start the work: `/rex-issue-lanes:start-team lineup <this folder>/lineups/alert-triage.json, <what to triage>`. Without it, `start-team` reads the issue lanes' lineup and coordinates their seats instead of the `triage-*` ones.

### Cloud lane

For the [sandbox service](docker-sandbox-environments/README.md#sandbox-service), set `LANE_CLOUD=se` on the Mac. Each launch starts with an empty board. Use the returned name for later commands. If local setup fails, check `se sandbox ls` and use the recovery commands printed by `up`. The service handles the save and deletion on completion.

The Docker instructions below apply with `LANE_CLOUD=docker` or the setting unset.

Rex shells look for installed mise tools last on PATH. The image includes `file`. Below 3 GiB free,
the lane warns the lead once per shortage, which ends at 4 GiB free. Owners confirm cleanup of merged worktrees and finished scratch.

One repo and the whole team in a VM in Docker's cloud, watched from the Mac's Rex app. After its [one-time setup](docker-sandbox-environments/README.md#set-up-once-per-mac), from `plugins/rex-agent-team/docker-sandbox-environments` in your clone:

```
./lane up billing     # clones the repo in .env's LANE_REPO
```

[Every lane command](docker-sandbox-environments/docs/commands.md) is on one page, ready to copy: each roster, rtk, a machine of yours or this Mac, and what to run after a change.

`lane-repo` points `origin` at the repo's current GitHub name after a rename. When GitHub does not give that name, it says that `origin` keeps the one given and how to change it, and the lane still starts.

Name a lane after its board, in letters, digits and `-`: the name is the team's. A lane starts with the board of the last lane of that name, as the Mac saved it (tickets, grades, notes, comments, messages, logbook), even when it clones another repo. The work that lane never pushed, from its newest save, is in `$HOME/.lane-unpushed`. A name never used before starts an empty board. A lane on the sandbox service or in a plain Docker container can [work straight in the Mac's Postgres](docker-sandbox-environments/docs/setup.md) instead, with `LANES_DATABASE_URL` in `.env`: nothing is copied, and a name used again goes on with its last board there too. For launches from the service's own page or a trigger, `LANE_CLOUD=se ./lane build` saves that address there as a plain key, in place of one saved before, and gives it to every lane of the image. `LANE_ROSTER=b ./lane up billing` runs that lane with roster B, another orchestrator (Neon, as shipped) over the same seats, on the same board and report cards; [the commands page](docker-sandbox-environments/docs/commands.md) lists every roster.

`local/plugins/<name>/` ships a plugin your repo's rules call to every seat (see [`docker-sandbox-environments/docs/starting.md`](docker-sandbox-environments/docs/starting.md#making-it-yours)).

`LANE_PLATFORM` builds the lane image for another processor, under a tag of its own that `./lane upload` sends only to a machine of yours with that processor, building it first when it is missing or older than your own (`LANE_HOST`, [lanes on your own machine](docker-sandbox-environments/docs/own-machine.md)): see [other processors](docker-sandbox-environments/README.md#other-processors). With another Mac in `LANE_HOST`, run `./secrets` and `./lane up` in a terminal: they ask for that Mac's login password, to open the Keychain where Docker keeps its sign-in and your keys ([on a Mac](docker-sandbox-environments/docs/own-machine.md#on-a-mac)). To run plain Docker containers without `sbx` on Linux machines or Macs using a multi-arch image (`./build-portable`, `LANE_PORTABLE_IMAGE`), set `LANE_RUNTIME=docker` (and optional `LANE_MCP_URL` / `LANE_MCP_KEY`; [plain Docker containers](docker-sandbox-environments/docs/own-machine.md#plain-docker-containers)). Such a lane has a second container beside it, `rex-keys-<lane>` (mitmproxy with `docker-sandbox-environments/lane-keys.py`), which holds your GitHub, workflow and MCP keys so that no agent can read them; a restart of it or of Docker ends the lane's access to GitHub, and a new start gives it back.

A team that needs another service of your app, such as Cloudflare, gets the key without being able to read it: on a plain Docker lane, `LANE_APP_KEYS="CLOUDFLARE_API_TOKEN=api.cloudflare.com/client/v4/graphql"` names the key in `.env` and the only addresses it works at ([its setting](docker-sandbox-environments/docs/settings.md), [the details](docker-sandbox-environments/docs/own-machine.md#plain-docker-containers)).

A team that needs files already on its machine gets those folders on a plain Docker lane: `LANE_MOUNTS="/home/me /mnt/data"` puts each at the same path in the lane, where every seat can read, change and delete what is in it ([its setting](docker-sandbox-environments/docs/settings.md), [the details](docker-sandbox-environments/docs/own-machine.md#plain-docker-containers)).

Plain Docker `./lane` forwards `-e LANE_MOUNTS` into the lane container (never the keys container) and `bin/lane-start` exports it into `$HOME/.lane-env`, so `hooks/team_guard.py` permits ticket scratch cleanup under writable `<mount>/.cache/<ticket id>`.

In a lane Vitest and pytest-xdist each run with 2 workers (`VITEST_MAX_WORKERS=2`, `PYTEST_XDIST_AUTO_NUM_WORKERS=2`), because its ten seats share 8 cores. Put another value in front of a command to give that command more. A team on a Mac or a server of your own keeps each runner's own count.

Your Mac [warns you about quiet lanes](docker-sandbox-environments/docs/starting.md#how-long-it-lasts) after `LANE_IDLE` seconds (default 1200). A started team gets one nudge per quiet spell and a wrap-up warning with an hour left; when the orchestrator's prompt holds a draft or open prompt and `team send` holds the nudge or wrap-up notice, `lane follow` reports it as held instead of claiming the orchestrator was poked. Before the team starts, the warnings go to you alone. The Mac keeps a receipt in `sync/` for each lane’s latest nudge.

To stop a cloud lane yourself, run `./lane rm billing`. Choose `y` to ask every seat directly to hand off and drop or block unfinished tickets, and wait for acknowledgements; quitting cancels the shutdown and tells the orchestrator to resume. If a seat cannot reply, `now` stops the team and starts the same checked save. The save archives independent nested Git checkouts separately and respects each checkout’s ignore rules. [Manual shutdown](docker-sandbox-environments/docs/ending.md#ending-one-yourself) explains how to leave it running.

When a lane ends, the Mac saves it as a run in a folder named for the lane: `~/.local/share/rex-lanes/<lane>/<date>-<time>-<id>/`, where `<id>` is the first 8 characters of the orchestrator's session id (the VM id's last 8 when none ran). Each run's `run.json` gives the lane, the session (null when none ran), the live workflow's id and the run's name there (both null when none was connected), the VM, the save time and the seats with each one's chats, so a tool reading saved lanes takes the lane from there, and a lane's runs sort oldest first. Folders saved before this layout stay where they are. Its `save.log` says how the save went: each file that did not come whole, and each saved under `lane-saved/same-name/` because a Mac takes its name for another's. While a trace, the record or unpushed work is missing, the lane stays up and what did come is in `<lane>/incomplete-<vm id>/`, which has no `run.json` and is not a saved run. [Ending a lane](docker-sandbox-environments/docs/ending.md#what-is-saved) lists what a run holds. Once it is all there, the run gets a row in the `saved` table of the Mac's `lanes` database, which notifies Postgres channel `run_saved`, so a listener such as trace-to-skill learns of each run as it lands. With `LANE_LINEAR_KEY` set, the run also holds the Linear board as the team found it (`linear/`), for an eval to start from, and as it left it (`linear-end/`), to score against, and `./lane linear` [copies the board](docker-sandbox-environments/docs/ending.md#the-linear-board) at any time.

On the sandbox service, `lane-done` sends a traced run's board outcome counts and seat breakdown to its workflow before asking the service to finish. If reading the board fails or times out, or `se` rejects the outcomes option, it sends the end without them. Docker lane saves collect a masked report from readable, nonempty boards on images with a compatible collector. The Mac validates the report and masks credentials before sending it. On the older workflow's unknown-field error, the Mac retries without outcomes.

When `LANE_CONVERT` is set, saved session logs under `.claude/projects`, `.codex/sessions`, `.pi/agent/sessions`, `.grok/sessions`, `.grok/agent-host/projects` and `.grok/agent-host/sessions` are converted into `atif/`.

While a lane runs, `lane-usage` writes a line every 15 seconds to `.local/state/rex-agent-team/usage.tsv`, which each run keeps: the 1-minute load, the CPUs, the memory available and in all, the swap used, the processes killed for memory and the share of time spent waiting on memory. Every 5 seconds it also looks for a command that has started 256 processes or more, kills all of it and tells the orchestrator which seat ran it; Rex, the seats' CLIs and the lane's services are never touched. Read `usage.tsv` to choose the VM size (`LANE_CPUS` and `LANE_MEMORY` in `.env`, one of Docker's shapes) before the next `./build && ./lane upload`.

To try [rtk](https://github.com/rtk-ai/rtk), which shortens the output of the shell commands a seat runs before the seat reads it, start a lane with `LANE_RTK=true ./lane up <lane>` for every seat, or `LANE_RTK=opus,terra` for only those seats (by roster name or by tab, as `agent3`), so the others are the run's comparison. Claude Code, Codex, Pi and Antigravity seats get its hook; Grok seats do not, as rtk has no hook for Grok. Each seat keeps its own record, and the lane's `rtk` wrapper drops any rewrite that places `rtk` (or `rtk proxy`) before a shell variable assignment (`NAME=...`) or rewrites a `vitest` `--version`, `-v`, `--help` or `-h` probe into `rtk vitest` (which injects `run --reporter=json` and launches the full test suite), leaving the command untouched. `./lane rtk <lane>` shows what rtk has saved each seat so far, and every 10 minutes a line per seat goes to `.local/state/rex-agent-team/rtk.jsonl`, which the run keeps with each seat's record in `rtk/` (read one on the Mac with `RTK_DB_PATH=<run>/.local/state/rex-agent-team/rtk/agent3.db rtk gain`). rtk's figures are its estimate of the command output it cut, so compare the seats' own token counts in their session logs too. A command that runs `eslint` is left as typed, since rtk's own run of it fails. Without `LANE_RTK`, nothing calls rtk.

For a front-end team, put `"impeccable": true` in its own file in `rosters/`: that team alone starts with [impeccable](https://github.com/pbakaus/impeccable), a design skill with a checker, and shows you its choices for a new page in the lane's [live view](docker-sandbox-environments/docs/starting.md#while-it-runs). It needs an image built since this was added ([how](docker-sandbox-environments/docs/starting.md#a-design-skill-for-a-front-end-team)).

Paste the address it prints into the Rex app (Shift-Cmd-P, Add Remote Host…), then use `/rex-agent-team:start-team` in the `orchestrator` pane. Setup, logins and fixes are in [cloud lanes](docker-sandbox-environments/README.md).

### Plan a big change first

`/rex-agent-team:plan-epic <note>` works on any machine. It turns your note into an epic: a README and one spec per PR, with rounds of questions for you, each carrying a recommendation. When the specs are settled, `board.py import-epic <epic folder>` puts one ticket per spec on the board.

## The person running the team

Set your name once, in the shell profile of every machine that runs a team:

```
export AGENT_TEAM_HUMAN="Sam"
```

- Your seat on the board is the name in lower case (`sam`). Like the orchestrator, that seat may act on any ticket and grade.
- Seats do not ask you what the code's established patterns already answer: they decide it and write `decided: <question>; options; picked <x> because <why>` on the ticket with `board.py note` (and on its Linear issue), where you reverse it with a comment. A vague ticket or an unsettled design question becomes a research ticket for the seat best graded at research. Only an action that needs your yes, or a sign-in or permission no seat has, comes to you with `board.py block <id> "<question>" --human`. Those tickets sit in the board's **Waiting on Sam** column. A seat that can work around the question adds `--keep`: the ticket stays taken and the question shows under Needs attention. The orchestrator never opens a question menu in its seat during a run; the guard hook refuses `AskUserQuestion` there, and the question goes on the board.
- Your comments reach seats as `[from sam] Sam commented on T12 ...`.
- The orchestrator can also ask you in Slack what it is blocked on you for, and you talk it over in the thread: [set it up once](docs/slack.md).
- In an epic, a spec's questions for you go under any `## For ...` heading. The template writes `## For the user`; you may put your name there instead. `epic.py questions` gathers the open ones, and `epic.py` JSON lists them under `for_human`.

Unset, the seat is `user` and the text says "the user". The board server and the seats read the variable when they start, so restart them after changing it.

## Lineups and rosters

Each setup reads a lineup, and the lineup names a roster:

| Setup | Lineup | Roster |
|---|---|---|
| Mac | `lineups/mac.json` (or `$AGENT_TEAM_MAC_LINEUP`) | `lineups/mac-roster.json` |
| MacB | `lineups/mac-b.json`, through `$AGENT_TEAM_MAC_LINEUP` | `lineups/mac-roster.json` |
| Linux server | `lineups/server.json` (or `$AGENT_TEAM_SERVER_LINEUP`) | `lineups/server-roster.json` |
| Linux server B | `lineups/server-b.json`, through `$AGENT_TEAM_SERVER_LINEUP` | `lineups/server-roster.json` |
| Issue lanes | `../rex-issue-lanes/lineups/lanes.json` | `../rex-issue-lanes/lineups/lanes-roster.json` |
| Alert triage | `lineups/alert-triage.json` | none: it lists its own `agents` |

A roster has an `orchestrator` and a list of `seats`. Each entry has `cli`, `model`, `reasoning`, `model_window` (a short name for tab labels) and `command`. Seats are named by position: `agent1`, `agent2`, ... (`lane1`, ... for the lanes). The shipped rosters put a Claude orchestrator over Claude, Codex, Antigravity (`agy`), Grok and DeepSeek-on-`pi` seats; `--dry-run` shows exactly what a launcher would start.

### Change a model

Edit the seat's `model` and `reasoning`. The `command` must start with the seat's `cli` and write them as `{model}` and `{reasoning}`, which the launcher fills in; a command that spells out a model or effort is refused. An `agy` seat has no effort flag, so its `{reasoning}` sits inside the model name (`gemini-4-neon-{reasoning}`).

A running seat keeps the model it started with. Restart it to switch:

| Setup | Restart one seat |
|---|---|
| Mac | close its pane (never the tab, which holds every seat), then run `launch/mac <repo>` |
| Issue lanes, alert triage | close its tab, then run the launcher |
| Linux server | `rex window close -s server <seat>`, then run `launch/server` |

On a Mac, a launcher run over a changed seat stops with `agent4 runs 'gpt-6.3-astra (high)', the lineup asks for ...` so the board never records the wrong model.

### Drop a CLI you don't have

Add `without` to the lineup, naming seats by `model_window`:

```json
{"lineup": "mac", "roster": "mac-roster.json", "without": ["grok", "deepseek"], ...}
```

Or delete the seat from the roster. Either way the later seats move up a number, so do it before the first start, or restart the whole team afterwards.

### Add a seat or a tab

Add new seats at the **end** of `seats`, so no one is renumbered. An extra tab that reuses a roster seat's model goes in the lineup as `"extra": {"watch": "haiku"}`, as the lanes do. A lineup may skip the roster and list its own `"agents": {"<tab>": {...}}`, as alert triage does; a lineup with both is refused.

Other lineup keys: `workspace` (the Rex session's label on the Mac), `store` (a Postgres DSN; without one the record is files), `board_port`, `board_bind`, `templates` (a folder whose files replace the run templates, such as `brief.md`), `paths`, `sessions` (a session-label prefix for a second team on one machine), and for the server `ssh_host`, `host_repo` and `host_lineup`.

### QA on released work

A merge does not ship: the orchestrator gathers merged PRs, about 5 to 10 at a time, and cuts a release (`gh release create`), sooner when a PR depends on one being live or a fix is urgent. A PR that touches migrations or release infrastructure gets a release of its own. After a release, a seat on MEDIUM or higher that did not build the changes checks them on the running app, once per release. Close each build ticket at merge and keep one QA ticket for the release, and the tracker issues, open until QA passes. Record failures and checks not run, file fixes against the same issue, and ask for any user-provided access as soon as the work is planned. Changes with nothing running to check close at merge with a reason. The `live-qa` skill describes the QA step.

### Group skills and rungs

A group is one team with its own operating manual: `skills/<group>/SKILL.md` and its `references/`, where `<group>` is the lineup's name (the run's `store.json` `team`). `/rex-agent-team:start-backlog` loads that skill first when it exists; a group without one, such as `server`, starts as it always has. `server-b` is the first group with a skill.

Every lineup lists its seats by rung in its `rungs` key, from `XHIGH` down to `LOW`. Opus is listed on XHIGH and HIGH, and the effort it launches at picks between them (high, xhigh or max sits on XHIGH, lower on HIGH); every other seat is on one rung, whatever its effort. Roster A and [lane rosters B to D](docker-sandbox-environments/docs/starting.md#rosters) launch Opus and Neon at high, and both sit on XHIGH and still take HIGH work; Astra, at high, sits on HIGH. So the lanes a team starts are fixed. Moving Opus between XHIGH and HIGH is an effort change in the roster, and moving any other seat is an edit to `rungs`:

```json
{"lineup": "server-b", "rungs": {"XHIGH": ["opus", "neon"], "HIGH": ["opus", "astra"], "MEDIUM": ["sonnet", "terra", "deepseek", "grok", "helium"], "LOW": ["haiku", "luna"]}, ...}
```

Seats are named by `model_window`. The orchestrator assigns each ticket to a seat on its step class's rung, then by grade within the rung; when that rung is busy a higher-rung seat may take it, never a lower one. It proposes moving a seat up or down a rung from its grades between runs; you make the change by editing `rungs`. The seat `grok` runs Grok 4.7 through `cursor-agent`. Grok (`cursor-agent`) seats run with `GROK_PROMPT_SUGGESTIONS=0` (and `[ui] prompt_suggestions = false` in lanes and team evals) so next-prompt ghost text does not hold `team send`. In the run's `team.toml`, each step class names a `rung` instead of a model. The template's `team.toml` puts `review` on XHIGH; `research`, `hard` and `database` on HIGH; `build` and `qa` on MEDIUM; `mechanical` and `trace` on LOW. A run keeps the `team.toml` it was started with, so one started before a template change keeps its old rungs until the orchestrator edits that file. With `"rungs": {}` any seat may take any ticket, and the orchestrator picks by what each model has done. `docs/tiering.md` explains the rungs for every team, and the group's `references/grading.md` the grades.

Every roster starts its seats without a tool that starts other agents: Claude seats run with `--disallowedTools Agent,Workflow` and Codex seats with `-c agents.enabled=false`. Antigravity (`agy`) has no such switch, so for its seats the hook below is the guard. The one local review per ticket is `scripts/review.py <id>`. Reopening a ticket or clearing a lost worktree (`worktree_gone`) resets the one-review gate for the new attempt while keeping it on intact carried PR branches. When the run's `team.toml` sets `review_command` (a shell command; only the orchestrator writes that file), review.py runs it in the ticket's worktree in place of the built-in read-only Sonnet review (no agent, shell or editing tools, so it runs no test suite and changes no file), so a repo whose pre-push hook wants the receipt its own review command writes gets it. The command is sent no diff (it reads its own) and gets `TEAM_REVIEW_BASE` set to `--base` (or the worktree's `origin/HEAD` default branch, falling back to `origin/main`, when `--base` is omitted) and `TEAM_CLI` set to the program the seat's command in the roster runs, such as `claude` or `codex`, in its environment so custom wrappers can diff the requested base and route by CLI instead of hardcoding seat names. `review_commands` names one per CLI (`codex = "..."`), which comes first. Optional `review_fallback` runs automatically with the same environment when the primary reviewer fails and a line of its output starts with a provider's rate-limit error (such as `API Error: Request rejected (429)`), recording `"local review by the run's review_fallback (primary rate-limited)"` on success. When an attempt reaches `LOCAL_REVIEW_ALERT` (3) local reviews, `review.py` prints a non-blocking stderr reminder to record valid findings with `board finding <id>` and stop for a redesign on any repeating class, and at 3 and every multiple of 3 sends one redacted non-blocking alert to the lead. `push_check` is a command for checks the push does not run by itself: `board take` prints it, and seats run it before every push. It stays empty when the repo's pre-push hook runs in the checkout: the push itself runs the hook, so seats first run only the tests, linter and type checks of the files they changed, and the repo's docs or contract check when it takes under a minute. `setup_check` is a command the orchestrator runs once at the start of a run, so a broken toolchain shows before any seat pushes. Both are empty by default; a cloud lane sets `setup_check` to `lane-ready --check`, which names what the repo's pre-push hook still lacks, and, on a lane with an MCP gateway (`LANE_MCP`), `lane-mcp --check` too, which names each installed CLI whose seats have no tracker tools. When no supported CLI is installed, `lane-mcp` says so.

Cloud lane preparation supports exact Bun pins and verifies each Bun tool's install receipt offline. Checkouts with pnpm pins or legacy pnpm tools still get pnpm on demand through Corepack. See the [pre-push hook setup guide](docker-sandbox-environments/README.md#the-repos-pre-push-hook).

## What the plugin enforces

### Hooks

Hooks are scripts a seat's CLI runs at set moments, so a rule does not depend on the seat remembering it. They act only in a session with `TEAM_RUN` set, which the launchers export in every seat (a Claude seat also needs `TEAM_TRANSPORT=rex`); anywhere else they do nothing. The plugin needs no other plugin or skill.

| When | What happens | File |
| --- | --- | --- |
| A session starts, or is cleared or compacted | The seat is told its name, who leads, which skills to read, which ticket it has, and what the team has already got wrong (with Postgres, in its earlier runs too). After a compaction it is told first to read its skills again | `hooks/team_start.py` |
| The orchestrator is given a message | Its first message from its person in a run is recorded on the board, once, as a hidden `started` event; a line one of the run's scripts typed (`[from minder] ...`) is not one. `board.orchestrator_started` reads it, together with any seat's or the person's own event in the run, or a comment in it, never a carried board's earlier runs | `hooks/team_prompt.py` |
| Before a tool runs | Refused: a subagent or workflow; a headless agent CLI (`claude -p`, `codex exec` and the like; asking one for its `--help` passes); a push past the defect-class stop; `gh pr merge` of a commit that did not pass `board ready`; anything a held seat could ship; deleting a folder that is not in a git worktree or a ticket's scratch (`$HOME/.cache/<ticket id>` or a writable `LANE_MOUNTS` `<mount>/.cache/<ticket id>`, with `:ro` mounts and non-ticket `.cache` folders still refused), or one only a variable names (a variable the same line surely sets, once, to a plain path is read as that path (the text of a quoted here-document does not count, unless a shell reads it or the line runs `source`, `eval`, `export` or `declare`); the refusal says that a yes does not lift it); a forced push to main or master; writing over a disk; reading a private key (`$HOME/.ssh/id_*`, or `$HOME/.ssh` and `$HOME/.aws` whole) or the machine's AWS or Claude credentials; a search (`grep -r`, `rg`, `find` without `-maxdepth`) of the home folder or above, or a non-git folder directly under it such as `$HOME/.cache` (`$HOME/.lane-unpushed` is permitted), or with `grep -r` or `find` without `-maxdepth` of a checkout with worktrees in it (a `grep` whose `--exclude-dir` leaves them out passes, a pattern after `--` stays one, and `{a,b}` or a glob that starts with a name, such as `docker*` or `$HOME/.cache/<PREFIX>*`, is judged by the folders it names there, and is refused when those are several worktrees). It is for slips: a seat set on getting around it can, and the orchestrator holds it. | `hooks/team_guard.py` |
| After a tool runs | Keys, tokens and passwords in the result are hidden before the model reads it (in Claude Code, not in what a failed command printed). A Codex seat's messages come as added context and its command's own result stays, unless a secret in it was hidden. A commit, a push, a PR opened or a ticket assigned starts the second AI | `hooks/team_after.py` |
| A seat is about to end its turn | It is sent back, once, if a checker warning has no answer (workers and the orchestrator alike), or — for workers — if its PR has unanswered open review threads (unresolved threads where a reviewer opened and the PR author posted the latest reply are skipped, while `board ready` still requires every thread resolved), a conflict or failing required checks, or a server it started is still up. Open threads, a base conflict, or both together are said once per state, not at every turn end, while failing checks still repeat every turn, and PR reminders point seats to `board bg <id> -- <command>` for slow tests or pushes. Clears `<run>/locks/down-<seat>.json` on normal stop before nudging `minder`. The second AI starts | `hooks/team_stop.py` |
| A seat's turn ends on a model or API failure (`StopFailure`) | Reads the failure payload, redacts secrets, parses any `reset after` duration (defaulting to 600s for rate limit, billing or auth failures and 60s for others), writes `<run>/locks/down-<seat>.json`, requeues delivered inbox messages for the seat, and nudges `minder`; `inbox.py wait`, `minder`, and `team send` hold queued messages until the cooldown marker is removed or expires | `hooks/team_stop_failure.py` |

Each CLI gets them its own way, and the launchers do it, in a Rex team and in a cloud lane alike. Nothing is installed.

| CLI | How it gets the hooks | What it lacks |
| --- | --- | --- |
| Claude Code | with the plugin | hiding secrets in what a failed command printed: it takes a changed result only from a tool that worked |
| Codex | `hooks/codex` adds them to its launch line | |
| Grok (`cursor-agent`) | the launcher writes `.grok/hooks/agent-team.json` in the folder it starts in, kept out of git, and starts it with `--trust`, without which Grok skips the folder's hooks | the message at the start of a session: Grok passes on nothing a start hook says, so the seat gets it with its first tool's result, and not again after a compaction |
| Antigravity (`agy`) | `--add-dir hooks/antigravity`, a folder the launcher also trusts | |
| Pi | `-e hooks/pi.ts` | |

When a CLI strips hook environment variables (such as `BASH_ENV` or Claude credentials), `hooks/run` restores `$HOME/.lane-env` if readable while preserving already-set Claude credentials as well as existing `TEAM_*` and `SE_WORKFLOW_RUN`/`SE_WORKFLOW_SEAT` variables. Hooks have been tried in real Claude Code, Codex, Antigravity, Grok (`cursor-agent`) and Pi sessions.

The shared filter masks `Cookie` and `Set-Cookie` values, including in old checker warnings when displayed or sent again.

A secret is recognised by the form its issuer gives it (Anthropic, OpenAI, GitHub, AWS, Google, Slack, Stripe and others), as the password in a connection string (not a placeholder there, such as `{password}`), as a Docker `sbx` MCP gateway URL key (`/gateways/sk/<token>`) or plain-Docker `rex-keys` MCP URL stand-in token (`http://lane-keys:7070/<token>/...`, hidden by `scripts/secrets_hidden.py`), as the value in `SOME_TOKEN=value` or a URL query `token=` / `access_token=` parameter (at least 16 characters including a digit or percent-escape), or as the value of one of the machine's own variables named `..._KEY`, `..._TOKEN`, `..._SECRET` or `..._PASSWORD` (at least 16 characters: a shorter one could be part of an ordinary word). Any other password looks like any other word, and is not hidden.

### The second AI

`scripts/checker.py` reads what a seat said against what it ran, and calls out its mistakes: tests it says pass and did not run, a change it says works and never ran, a "ready" that isn't, skipped checks, feedback ignored and others. It also records when you or the orchestrator had to correct a seat. One check records a kind once, and a line already called out for the seat is not called again. `skills/mistakes.toml` lists them, each with what it is and what it is not; edit that file to change what is looked for. Haiku does the reading, with the ticket's spec (its first 6000 characters, secrets hidden), on your own Claude login, in the background: the seat never waits, and one check takes one to three minutes, at medium effort whatever you have saved for the model. While one runs, one more waits for it at most, and reads everything said by then. A mistake counts only when the line it quotes is really in the session, and Sonnet, which reads more of the session and looks for what makes the call wrong, lets it stand. Sonnet also gets the text of each file under the run folder or the ticket's worktree that a call names by an absolute path or a `plans/`, `ran/` or `notes/` one (secrets hidden), as it is now, with its modification time, within its share of what it reads.

Each one is saved with the run's record (Postgres, on a Postgres run), listed on the board under "Needs attention" until its ticket is done (one on no ticket, until the run ends), and counted beside the seat's name. The seat gets a warning at once: what it did, the line it said, what shows it, and what to do now. A seat that cannot take the message is tried again each minute. The warning stays red until the seat answers it with `board answer <number> "<what it did>"`, and a seat (worker or orchestrator) that ends its turn without answering is sent back, once. The same kind again goes to the orchestrator too. On a Postgres run a mistake outlives its run: every session that starts is told what the team has got wrong so far, a line for each kind, and one line of the kinds that seat itself repeated this run. None of this holds a seat: `board hold` does. When the provider returns HTTP 429 (`rate_limit_error`), `checker.py` records the cooldown expiry in `locks/checker.cooldown` (from any `reset after` duration, or 10 minutes by default), skips `claude -p` while it is active, and alerts the lead once per cooldown window with secrets hidden. When `claude -p` fails with `no_credential` or `Not logged in` on one seat, `checker.py` writes `locks/checker-no-cred-<seat>` and alerts the lead once for that seat with secrets hidden (without pausing checks on other seats), clearing the marker on that seat's next successful check.

It can be wrong. `board wrong <number> "<why>"` (the orchestrator or the person) strikes a call. To see what it would say about a session you have: `scripts/checker.py --try <session file>` records nothing. On a Postgres run, every call is a row: `psql <the lineup's store> -v team=<team>`, then

```sql
select body->>'ts' as at, body->>'for_seat' as seat, body->>'kind' as kind, body->>'what' as what,
       body->>'quote' as line, body->>'proof' as proof, body->>'fix' as fix
from events where team = :'team' and body->>'op' = 'mistake' order by n desc;
```

### Watching PRs

No seat watches a PR. `hooks/pr_queue.py`, a script with no AI in it, reads the open PRs of the repo (`TEAM_REPO=OWNER/NAME`, else the repo the run was started in) once a minute, and at once when a board change concerns a PR or the run starts (`scripts/wake.py` nudges it; where the run folder cannot hold that named pipe, it says so in its log and reads once a minute only). A ticket's unmerged PR that is not open there is asked for, by its number, in each other repo a remote of the ticket's worktree or its recorded `--repo` names (a second repo, or a fork's `origin` and `upstream`, including after the worktree is removed), and a message about one says to pass `--repo OWNER/NAME`. Each PR of the repo's own people (owner, member or collaborator: a stranger's PR is not watched) that GitHub is done with at its head (every check finished and every review bot reviewed, or a check failed, or a conflict) is written to the board's "Clear on GitHub" column with the time, and a second step messages the orchestrator about each row on one of the run's tickets it has not been told, with each open thread's id and text and, for a row with open threads or nothing left on it, each point a review bot wrote only in the text of its review of that head, with its link, and records that it did. A PR on no ticket stays on the page only, marked "on no ticket: not told", and is looked at on the watcher's first read and then every tenth, so its row can be about ten minutes old; attached to a ticket, it is read at once. A row whose PR has closed since, or has a newer head, is not told, and one whose ticket waits on the user is told once per head, in an earlier run of a carried board too. Nothing is sent until anyone but the run's own scripts has written to the run (`board.orchestrator_started`: the orchestrator's first message from its person, a seat's or the person's event, a comment): the rows are on the page meanwhile, and the first of these sends the ones held. A review bot still reviewing twenty minutes after the head was pushed (the first check suite or commit status made at it, else, in a repo with neither, its commit date) gives a `reviewing` row. After an hour, a check run or review bot still unfinished gives a `stalled` row. Re-run a stuck required check. For a slow review bot, the orchestrator can act on either notice or as soon as someone has reviewed the head. If no bot finished, the orchestrator reviews the whole diff. Once required checks pass and threads are resolved, use `board ready <pr> --without <bot>` for the slow bot. With no checks, allow five minutes for a review to start. A bot whose checks at the head all ended failed, skipped or neutral did not review—even when it left a thread reply at the head—and holds nothing up even if every bot declined (`board ready` lists it under `did not review`), and nor does a bot whose newest comment for the head is an explicit CodeRabbit terminal-failure notice with no succeeding check run or newer review on that head. A PR with nothing else left on it whose base branch has since changed a file the PR also changes (Markdown aside: no test runs it, and nearly every PR adds a CHANGELOG line) gives a `stale` row naming the files, which asks for a trial merge of the base in the PR's worktree, the tests of those files and `git merge --abort`, since its tests ran on the older base: if they pass the PR goes to `board ready` with no push, and only a failure means a rebase, a fix and a push. A comparison GitHub cuts short (it lists at most 300 files) is `stale` too, as unknown; a compare GitHub refuses leaves the PR clean. A new row is written when the head, the state or the open threads change. The orchestrator passes the message to the seat. So a seat pushes and ends its turn. Its log is the run's `locks/pr_queue.log`.

The open threads' text is passed on only when a bot installed on the repo or one of its people (owner, member or collaborator) wrote it, because what reaches a seat instructs it, and anyone can comment on a public repo. Bot messages omit HTML comments, images and collapsed details, including prompts for agents. The thread link stays in the message. When the default branch breaks, the orchestrator hears it too, on the same terms. Both `hooks/pr_queue.py` and `scripts/minder.py` pause while `run/ended` exists (`board left --end`), resume if `board left --resume` reopens the board, exit when the session closes, and catch `board.Refused`. `scripts/minder.py`, also with no AI in it, sleeps on its named pipe (`<run>/locks/minder.wake`, `scripts/wake.py`; where the run folder cannot hold that named pipe, it says so in its log and sleeps on the clock, up to a minute) with an adaptive clock (up to ten minutes when idle, a minute while held messages, queued inbox messages, untold mistakes or active `running` holds remain, and the exact deadline of the next taken ticket about to go quiet, review-state background job about to cross `quiet_min`, or held message about to pass ten minutes). On a wake it tells a seat each mistake the second AI called out, sends each message held with `team send --when-idle` once its seat's open prompt is gone, types an inbox message still queued for an idle seat that is not Claude (its hooks run only in a turn), or for an idle Claude that runs without the plugin's hooks (all of them in one), and releases a `running` hold as soon as its server exits. Once the orchestrator has received its first message from its person (`board.orchestrator_started`) and its pane is not busy, it sends the roster's lead tab one line of counts only when a seat or ticket is newly on it (each line is recorded as a hidden `counted` event, and one that only loses names is not sent), staying quiet while a manual shutdown lock (`locks/shutdown-*`) is active. A line with a late message, or with a free seat that may take a ticket the last line with a free seat did not offer, goes at once; any other waits until ten minutes after the last one. It names free seats while the board holds a ticket they may take, idle seats with nothing on the board at their rung (a seat whose own ticket is in review is left out), taken tickets gone quiet (never the orchestrator's own, nor one whose own background job still runs with a log modified within `quiet_min` minutes), tickets in review (never the orchestrator's own) whose `board bg` or `board ran --bg` job wrote nothing for `quiet_min` minutes, messages held over ten minutes, and tickets where the orchestrator has not answered the user's last reply, plus a ten-minute reminder for any server still left running. On turn end (`Stop` / `StopFailure`) or every ten minutes it also checks `<run>/locks/down-<seat>.json` (redacting marker detail) alongside each seat's screen (matching model errors case-insensitively, including Claude's `API Error: Request rejected (429)`, `rate_limit_error`, and `You've hit your limit`): a seat whose turn ended on a model error is recorded `down` on the board immediately (the orchestrator even before it starts, so on a cloud lane your Mac still shows a notification) and failing workers are named to the lead once started, and `up` is recorded only once both the marker is gone and the screen clears. Each launcher starts both.

### Holds

A seat that breaks one of these rules is held until it fixes it. A hold is recorded on the board, shown in red under "Needs attention" at the bottom of the page, counted beside the seat's name, sent to the orchestrator (except one for unread skills, which the seat clears itself by reading them), and listed under "What went wrong" in `board handoff`. A held seat can always read, send messages and use the board.

| Rule | What is refused | How it ends |
| --- | --- | --- |
| Read your skills | edits, commits, pushes, opening or merging a PR, `team assign` | the hook sees the seat open each skill its ticket names, in this session and since its last compaction |
| Stopped by the orchestrator or the person (`board hold <seat> "<why>"`, which prints the redacted reason and that edits, commits and pushes are blocked until `board release <seat>`) | the same | `board release <seat> "<why>"`; only the person releases the orchestrator |
| Finish your own PR | a new ticket, while a PR of the seat's in review has open threads, a conflict or failing required checks (only the seat's own `board take` records this hold; `team assign` and `board reassign` refuse without holding the target seat) | the PR is clean, or its ticket is blocked |
| Done means run | `done`, `put --done` and `ready` on a ticket with a PR and no real run | `board ran <id> <command>`, run in the ticket's worktree (a ticket with no PR: else its `$HOME/.cache/<id>` scratch, recorded with no commit, which a PR attached later does not count), works (`ran --bg` runs it detached and messages the seat when it ends), or the orchestrator records `board norun <id> "<why>"` |
| No servers left up | `put`, `note --pr`, `drop`, `block` and `done`, while a server the seat started listens in the ticket's worktree | it is stopped |

When checking another seat, the board excludes its foreground CLI only when the seat, run, roster executable and plugin arguments match. Child servers and uncertain matches still count.

A PR that needs work and has no seat on it also comes before any new ticket.

On a Postgres run a skill read is recorded without waiting for the board lock, so a busy board does not lose it. A run kept in files still takes the lock.

A compaction re-arms the skill-read hold on a CLI whose session-start hook says the session was compacted (Claude Code): `team_start.py` records a `compacted` event, and only reads after it count. Codex, Antigravity, Grok and Pi report no compaction to the hook, so their seats are unchanged.

When `team send` holds messages for the orchestrator past ten minutes because a draft or open prompt blocks delivery, or when `queued` inbox messages for the orchestrator sit unread past ten minutes outside a `StopFailure` cooldown (such as behind a stuck background task or busy CLI), `minder.py` records `held_lead` (redacted, with distinct wording for queued inbox stalls) and emits `held_lead_clear` only once both `when-idle` and queued inbox files are empty, so Mac `downs.sql` surfaces a notification instead of queuing a self-addressed late alert behind the same blocker. Worker seats with messages held or queued in their inbox past ten minutes outside cooldown are counted in `late` to the orchestrator, and `minder.py` schedules `next_wait` wakeups for queued inbox deadlines.

The hook reads commands and edit tools: a file changed by a shell command is not refused, but its commit and push are. What a script file does when a seat runs it is not read, and not refused. Only `rm -r`, `find` and `git clean` are read as deleting a folder. A board or a GitHub that cannot be read refuses nothing.

### Assigning, handing off and reopening

`team send` masks recognized secrets in the message before holding, storing, logging or delivering it,
including delivery to Claude.
Text with a newline or over 600 characters is also saved to a file in the run's `msgs/`. Over Rex a Claude seat gets such a
message whole, with the file's path after it, up to 4,000 characters. A longer one, one with a control character, `No such file`
or `can't open` in it (Claude Code could miss it), any other seat, and an idle Claude without the plugin's hooks get the path.

Seats run the board and the messages as `bin/board` and `bin/team`, which find a Python that is new enough whatever CLI runs them.

- `team assign <seat> <ticket>` checks that the seat may take the ticket, shows the ticket's class and rung, records the assignment on the board, clears the seat, and sends one message with the brief, the ticket and the skills for its role (`skills/roles.toml`). From that record on, the minder, the check for PRs nobody is on and the seat's own session start count the seat as busy with that ticket, for up to five minutes, until it takes it; the ticket itself stays open. No other seat's `board take` gets it meanwhile, but you can assign it to another seat at any time. The message explains how to open each skill directly so the read counts. It also delivers a ticket `board reassign` gave the seat, telling it the ticket is already its own. The message names the ticket's scratch, `$HOME/.cache/<ID>`, in the board id's exact case. `--seat <name>`, before or after the verb, names the sender of `team send` and `team assign` when `--from` does not; the other verbs accept it and ignore it. `team send ... --log "<event>"` sends a message and logs it; the label is up to 41 letters, digits, spaces and `_ - . ,`, and starts with a letter or digit. Any other label, there or in `team log`, is fitted and the message still goes: other signs become spaces, it ends at the last whole word that fits, secrets are hidden first, and the label that was logged is printed. An empty one, one with a line break or control character, or one with no word left that fits still stops the send, and the error names the limit, the allowed characters and an example. `team send` does not refuse a busy seat: a Claude seat gets an inbox message, and so does a busy Codex, Antigravity, Grok, Cursor or Pi seat over Rex, whose `team_after.py` hook hands it over with its next tool result and whose `team_stop.py` hook holds its turn until it has read it, secrets hidden; the output says `delivered`, or `queued: it takes it at its next tool call`. An idle one on those CLIs gets the line typed (an Antigravity seat once its draft is gone; when any part of the line is still in its box a few seconds later, over Rex or cmux, `team send` presses Enter once more), and the minder types a message still queued for one that went idle. Over tmux or cmux a busy Pi seat is refused, or held with `--when-idle`. `--when-idle` and `--force` are still accepted: `--when-idle` holds a message only for a seat with an open prompt (a typed line would answer it), or a busy Pi seat outside Rex, and the minder sends it once the prompt is gone or Pi is idle. `inbox.py post` refuses only a seat whose CLI has none of these hooks. A Claude, Antigravity, Codex, Grok, Cursor or Pi seat whose prompt holds a draft, idle or busy, is never typed over, `--force` or not: a line that would be typed is held and the minder sends it once the prompt is empty. An idle Antigravity seat showing its inline feedback survey (`How's the CLI experience so far? ... [0] Skip`) is not mistaken for a scrollback draft: `team send` dismisses it with `0` before typing, or holds/refuses with a survey-open reason if it stays up. An inbox message is not held for a draft. Over Rex, an open prompt (`blocked`) is taken from any CLI's own report; busy and idle come from the report only for Claude seats, and from the captured screen for the others (Codex matches legacy ` · Working · ` plus Codex 0.179+'s bullet/spinner `(... • esc to interrupt)` status line and streaming `← for agents · esc to interrupt` footer with or without right-aligned warning badges).
- In a cloud lane run `lane-ready` when creating a worktree, before tests or a push. Without a setup script, tracked pnpm projects with a sibling lockfile get a frozen install if offline verification fails, and tracked npm folders with a `package-lock.json` get `npm ci` when they are not installed from it (reporting failed `npm ci` output directly instead of telling the caller to run `lane-ready`); either is skipped when git does not ignore its `node_modules` from an enclosing ignore source (a nested folder ignored only by its own `.gitignore` is skipped). Run `lane-ready --check` to verify offline.
- `board take <ticket>` by name also starts a ticket on top of one in review. On your own ticket in review it prints the ticket again. `board add`, `board note` and `board put` accept optional `--repo OWNER/NAME` (and auto-capture `repo` from the ticket worktree's `origin` remote when `--pr` is recorded without explicit `--repo`), which `board left`, `board outcome`, `board backfill`, `pr_checked`, `board take` and `hooks/pr_queue.py` use to keep resolving secondary-repository PRs after a ticket's worktree is removed or cleared; standalone `board note <ticket> --repo OWNER/NAME` is accepted (chief-only when changing an already recorded repo). `board note <ticket> "<line>" --pr <n>` moves a ticket to review. A note or handoff that calls a PR open which the ticket does not have prints how to record it, since nobody is told of a review on a PR no ticket has. `board note <ticket> --spec <path>` (the orchestrator or you) gives a ticket a new spec, and `board note <ticket> --worktree ""` (chief only, refusing when the path still exists on disk) clears a missing carried worktree (`worktree_gone=True`).
- At review handoff, `board put` and `board note --pr` advise rerunning `board ran` if the recorded run used uncommitted changes or a different commit from the local worktree HEAD. The handoff succeeds. `board ready` still checks the remote PR head.
- When the lead explicitly defers a conflict, use `board block <ticket> "<owner, dependency and resume condition>"`. Track the dependency, then `board reopen <ticket> "<why>"` without `--defect` and return the PR to its owner first. All push, review and merge checks still apply. `board block` again on a blocked ticket, by the seat that last held it or the orchestrator, replaces the reason without a reopen, and with `--human` turns it into a question for you. On a question that already waits on you, the orchestrator's `board block ... --human` replaces it; without `--human` it is refused.
- `board handoff <ticket> "<state; what's left; next step>"` is shown under the ticket. `board handoff <ticket>` with no text prints the ticket's last one. `board handoff` alone prints the text for the project's "Pick up here" issue and names the started tickets with no handoff; `--seat <seat>` (before or after `handoff`; the orchestrator's own only after it) prints a seat's history and its numbered `## Mistakes` rows for this run (or `(none)`).
- `board left` names what stops the team from ending: a reply from the user that the orchestrator has not answered on its ticket, a merged PR with no `board outcome`, a ticket still taken, a started ticket with no handoff (a PR still open needs only its ticket's handoff). It also names a done ticket whose PR is still open, and needs a handoff written since the ticket was last taken. It exits 1 while any is left. In a cloud lane, `lane-done` runs `board left --end`. Manual wind-down does the same once all seats reply. This checks for unfinished work and closes a clear board to changes and comments under one lock. The orchestrator or the person can close a board or reopen it with `board left --resume`. Only tickets this run picked up count.
- After `board done` and a merged `board outcome`, the board prompts the owner to run `board worktree-rm <ticket>` from the root checkout. It finds the main checkout from the ticket's tree, so any folder outside that tree works, also with one repository inside another; from inside the tree it is refused. Use it only for a worktree you created; the orchestrator may also remove a done, merged tree it did not create (from an earlier run, or whose creator's session is gone), under the same checks. When a ticket changed hands, neither the seat that made the tree nor the one that finished may remove it: the orchestrator does. A done ticket that never had a PR counts too: its tree's commit must be on the remote's default branch, as last fetched, in place of the checks against the PR, or—for a clean detached checkout—match a merged ticket's `outcome["head"]` on the board or be reachable from `refs/remotes/origin/` (local branches not on the default branch and local-only detached commits remain refused). On a ticket with no merged outcome, or a merged one that is not done, it removes nothing and names the step to run first (`board done <ticket>` for a chief or a merged ticket missing only `done`, or `board put <ticket> --done` / asking the orchestrator to run `board done <ticket>` for a worker seat on an unfinished no-PR ticket). Stop services and save needed output first. **Ignored files go with the tree.** The command checks the registered linked checkout against the PR branch and head, refuses dirty trees or ones still in use by open tickets, keeps the branch and verifies removal from Git and disk. A running `board bg` or `board ran` in the directory prevents removal until the job ends. Clean checks and `git worktree remove` run under the directory lock outside the global board lock so other tickets' board writes are not blocked, while `board note --worktree` and `board reopen` take a non-blocking shared directory-lock check so no ticket attaches or reopens a worktree mid-removal. `board note --worktree` also says when that worktree ships `.githooks/pre-push` and git runs no pre-push hook there, so a push would go unchecked. On a merged standalone clone (whose `.git` is a directory rather than a linked-worktree file), it refuses with a standalone-clone message and points to `board scratch-rm <ticket>` when the clone is under `$HOME/.cache/<ticket>`. If Git succeeded but the board could not save the receipt, rerun the command to verify removal and finish the record. The board has the removal, so tell the lead only of a tree you kept, and why.
- `board bg <ticket> -- <command>` runs any command (a push, a review, tests) detached in the ticket's worktree (or, for a ticket with none, its `$HOME/.cache/<ticket>` scratch, which it makes when it is not there, and says so; `board ran` makes none and refuses), prints `(pgid <n>)` in its launch line, warns on stderr without refusing if another background job for the same ticket is already running, logs it to `RUN/ran/<ticket>+bg-<UTC>.log` and messages the seat its exit code and the commit it ran on (with "with uncommitted edits" when the worktree had any, "(git status timed out)" or "(git status failed)" when that check took over 10 seconds or failed, which never holds the command up, or `unknown` in a scratch that is no git folder) when it ends, with the command cut to 200 characters; it records no real run. It refuses commands that wrap `board` or `team` (directly, via `uv run` or Python, or inside a shell): run them directly instead. board's own `--run`/`--seat` (and `ran`'s `--bg`) are taken as board's anywhere in a `board bg` or `board ran` line, even after the command; a trailing one that differs from the run or seat in effect stays the command's own, and the command gets `TEAM_RUN` and `TEAM_SEAT` while lane tracing variables (`SE_WORKFLOW_ID`, `SE_WORKFLOW_LANE`, `SE_WORKFLOW_RUN`, `SE_WORKFLOW_SEAT`) are stripped and bracketed IPv6 literals (such as `[::1]`) in `NO_PROXY`/`no_proxy` are normalized and deduplicated in the child environment. Typed in a subfolder of the folder they run in, `board bg` and `board ran` say so on stderr and name the `cd` to put in the command, since tests run from the wrong folder can pass with nothing in them. The guard judges the command as if typed in the folder it runs in, so a push for a ticket at the defect-class stop is refused wherever the line is typed. `board scratch-rm <ticket>` deletes the ticket's `$HOME/.cache/<ticket>` scratch, the id in its exact case, for a CLI that refuses `rm -rf`.
- A note, block, round, ruling or `put`/`done` note over 300 characters, or a handoff or answer over 600, is kept whole in `RUN/notes/<ticket>-<UTC>.md`, and its row holds the first 240 characters (540 for a handoff or answer) and that path. `board add`, `import-epic` and `note --spec` keep a spec's text (secrets hidden) with its path, so `board take` of a ticket carried from an earlier run whose spec file is gone writes it back to `RUN/plans/issues/<ticket>.md`; one whose worktree is gone is taken with the `git worktree add` line for its branch printed first. A carried ticket with neither is refused, by `team assign` before it clears the seat, naming `board note <id> --spec PATH` for a missing spec and `board note <id> "its branch" --branch BRANCH` or `board note <id> --worktree ""` for a missing worktree with no branch.
- `board reopen <ticket> "<why>"` sends a ticket back. Add `--defect` when the work was wrong: only that costs the grade. The ticket keeps its recorded real run. `board put` on a blocked or waiting ticket refuses and names `board reopen <ticket>` first.

### Grades, the defect-class stop and the toolkit

Assignments and session starts list required skills. Open each path directly with your read tool or
`cat <path>`, including after compaction. A loop over names does not count.

A takeover costs the previous holder an F, and `board reassign` prints the command that gives the points back when the move was not its doing. If an eligible holder hands off before starting work,
a chief can correct the spec and use `board note <id> "<why>" --class <class> --spec <path>` to raise
the required rung above the holder's. Reassigning that attempt to a verified qualified seat then
counts as neither a drop nor an F on its seat and model cards.

The orchestrator records each review round as it ends, with its cause: `board round <id> fix|spec|rebase|note|repeat "<line>"`. Only a `fix` round lowers a grade; a round on GitHub that nobody recorded costs what it always did. The report cards show every PR's rounds and causes, this run's grade apart from all time, and any defect class a seat has had on two or more tickets. `board cards` also lists the PRs whose rounds are missing from the record.

The orchestrator grades every finished ticket, with a PR or without one, and every ticket left blocked after a seat worked on it. It breaks the work into the parts it touched and gives each a letter and a reason: `board.py grade <id> "<what happened>" --work "front end" --part "followed the brief: A, every screen as drawn" --part "phone layout: C, the table runs off the page" --difficulty "<...>" --strengths "<...>" --weaknesses "<...>"`. The grade is the average of the parts (A 4, B 3, C 2, D 1, F 0). A merged PR (`board.py outcome`) has one part more, its review, which loses a point per `fix` round and per follow-up; until the other parts have letters, that is its grade. Work with no PR has no grade until it is given letters. `--plan "<letter>, <why>"` grades the plan apart from what was built from it.

Judged deductions then come off, each with its event (`board.py grade <id> "<event>" --deduct <code>`); the codes are in the run's `report-cards.md`, and the orchestrator has a card of its own. `--deduct <points>` takes points off for a reason no code names, and `--give-back <points>` returns some. `board.py show <id>` prints a ticket's grades with every reason, and `board.py cards` lists the finished and blocked tickets nobody has given letters.

The orchestrators make the types of work themselves. `board work` lists the ones every lane uses, with what each covers and its models, the best first, and `board work "<type>"` shows every grade of one. A new type is named in `--work` and described with `--means "<what it covers>"`; `board work "<name>" --into "<type>"` puts two names for one type together, in the grades given before too.

`board regression <id> "<what broke>"` takes two points off work that broke something: a merged PR, or a finished ticket that had none, such as switching a feature on.

`board models` shows every lane's grades by model: the average on PRs, on work with no PR and for each type of work, and what the last run said it was good and bad at. `board models <model>` adds what every run before it said, and each grade with its reasons.

On a Postgres run, each ticket's grades are one row of the `grades` table. Its `results` column is a JSON list with an entry per attempt: agent, which attempt at the ticket it was, model, effort, PR, points, letter, each part's letter and reason, each deduction and point given back with its reason, and the orchestrator's words. An attempt graded again keeps its earlier entry, marked `replaced`. The `events` table keeps the full history. Lanes add their grades up across all lanes, by model: [grades from every lane](docker-sandbox-environments/docs/starting.md#grades-from-every-lane). For each valid review finding the seat records its defect class (`board.py finding <id>` prints this ticket's active classes first with their stable numbers before listing all run classes, and the seat picks one by number or adds one with `--new "<why it is different>"`); at the second finding of one class the ticket stops until the orchestrator records `board.py ruling <id> redesign "<what changes>"`, and the redesign lands in the same PR. Reaching `FINDINGS_ALERT` (5 findings since the last redesign without a repeat class) prints an alert and surfaces the ticket in `Needs attention` without blocking pushes or merges. `board.py ruling` counts redesigns across pre-PR and post-PR work on the same attempt (resetting only when the ticket moves to a new PR after `reopen`); from the second redesign ruling on, `ruling` prints that the part the findings are in has to come out without refusing anything. The round's other findings are still recorded on the stopped ticket, and a second class that reaches two keeps it stopped until a ruling of its own. There is no review-round limit. `board.py ready <pr>` and `board.py size <id>` check a PR before merge and a spec before it is built (`templates/team-run/team.toml` defaults `max_pr_lines` to 800 changed lines outside tests and lockfiles). When `--base` is omitted, `board.py size` diffs against the worktree's `origin/HEAD` default branch (falling back to `origin/main`). When the ticket has no recorded worktree, `board.py size` measures the linked git worktree you are in (never a main checkout) and reminds you to record it with `--worktree`. Once the ticket's worktree has more changed lines outside tests than `--lines` plans, they are measured instead, with a warning.

`board.py ready <pr>` reads the PR's head, its unresolved review threads (each open one named by id), whether every review bot finished at the head, whether it conflicts with its base branch, its checks and the default branch's checks, and exits 1 with what is not ready. It also prints how many points the review bots wrote only in the text of their reviews (`review text with no thread: <n> points (<bot> at <commit>: <n>, <link>)`), on any commit of the PR, since GitHub does not say which are answered; they never make it refuse. It knows them by a line such as `Architecture findings:` or `Nitpick comments:` above them, and also extracts HTML `<details>` `Additional comments` blocks when not already present in the fenced prompt block (redacting secrets in both `board ready` and `hooks/pr_queue.py`). Only checks the base branch requires hold a PR: a failing or running check it does not require (a security scan, a review bot's check) is printed as not waited on, from GitHub's `mergeStateStatus` (`UNSTABLE`) at the head and each check's `isRequired` on the default branch, and a repo that requires none is held by none. `isRequired` answers for the PR's own base, so for a PR stacked on another branch the default branch's checks are read whole; when the head moves while it reads, it stops with an error (exit 2) and asks to be run again. A review bot finished at the head when its summary comment says so, or it left a review on the head commit, or it left no review because it found nothing and its check suites say so: every suite of its app that GitHub matches to the PR succeeded or was skipped at the head, and every workflow of that app that ran (was not skipped) on the commit the bot last reviewed succeeded at the head too, so a review workflow that failed there on findings cannot go missing now. A failed run, no run, or nothing readable on that older commit refuses. By default, any check run still queued or running at the head holds the PR, whoever owns it and whether or not it has posted yet. A bot whose check runs at the head all ended, with one failed or none passed (out of quota, most often), did not finish a review, and waiting cannot change that: `ready` prints `did not review: <bot>: <the run's own title>` and never holds the PR for it, whether or not another bot reviewed the head. A bot whose summary marks a review `failed` at the head, with the rest completed or never started, did not review it either, and is printed the same way: `did not review: <bot>: <review> failed in its summary`. A bot whose newest comment for the head carries CodeRabbit's explicit terminal-failure notice (`coderabbit-review-terminal-notice:v1:<head>` and `failure by coderabbit.ai`) with no newer comment or review on the head and no succeeding check run there is auto-declined as `did not review: <bot>: review failed (terminal notice)`, clearing its stuck non-completed check run while leaving required checks, open threads and default-branch checks enforced. A run list longer than one read returns is never taken as a decline. A check run GitHub lists as null has not been read: `ready` prints `GitHub has not finished listing the checks` and exits 1, `--without` does not clear that, and that run list is never taken as a decline; running it again reads the list anew. A null check in the default branch's list makes `ready` read that branch's checks whole. A bot that leaves no check run when it cannot review, only a comment, still holds the PR, and so does a PR where every bot only commented (`no review bot has reported on it`).

`--without <bot>` accepts a bot login from a review or comment, or an app slug from a check run GitHub matches to this PR at its head. You can repeat the exclusion after the run finishes without posting. A suite with no readable run or no app slug supplies no name. Repeat it for each bot you skip. It clears that bot's pending reasons and `no review bot has reported on it`. The output lists the first line of its newest comment or `no comment`. Unknown names are refused. Open threads, required checks, mergeability, default branch checks and the ticket's real run and defect-class rules still apply.

When GitHub's GraphQL rate limit is used up, `board ready` says so and gives the reset time from the response headers.

`board ready` finds the PR's ticket by the repo of its worktree, and asks GitHub for that repo's current name when it differs from the one given, so a renamed repo's ticket is found. With no ticket it prints `ticket: none on this board has PR <n> in <repo>`, and names a ticket with that number in another repo: none of the checks tied to a ticket (its real run, the defect-class stop, an audit hold) ran.

`board ready` also prints `approval:`, GitHub's review decision (`none required` when the base asks for none), and, when every check above passes but GitHub's `mergeStateStatus` is still `BLOCKED`, a line saying GitHub still blocks the merge; its exit code does not change. Every seat pushes and reviews as one GitHub account, so on a repo whose base branch requires an approving review no seat can approve: the project adds the team's account or app as a bypass actor on that rule, or the user gives the orchestrator a ruling for the run to merge with `--admin` once `board ready` passed and says the approval is all GitHub blocks it on (the `orchestrator-loop` skill, "Merging"); any other branch rule is asked about on its own. The guard still requires `board ready` at the merged head.

Seats read their skills by path, whatever their CLI. The skills are sorted by who reads them: `skills/everyone`, `skills/builder`, `skills/qa`, `skills/research` and `skills/orchestrator`. `skills/roles.toml` says which ones each role and step class reads, and `board take` names a ticket's. `skills/everyone/noslop` is read on demand, not at start: it checks or rewrites prose for AI writing tells (adapted from compound-engineering's `ce-noslop`, MIT, its license beside it).

## The board and comments

`board ran` prints the checkout revision and whether it had edits (or that they were not checked, when `git status` failed or took over 10 seconds; that holds no merge), or identifies scratch and flags a missing registered worktree. A successful `ran --bg` message points to that scope in the log.
`board ready` names declined and explicitly excluded reviewers. With exclusions and no pending reviews,
it says so without counting the exclusions as completed reviews. The readiness rules stay the same.

| Setup | Board | Who can read it | Comments |
|---|---|---|---|
| Mac | `http://127.0.0.1:8897/` | this Mac only (unless `board_bind` changes it) | yes |
| Linux server | `http://<server's tailnet name>:8897/` | devices on your tailnet | yes |
| Issue lanes | `http://<Mac's tailnet name>:8899/`, or `http://127.0.0.1:8899/` without Tailscale, and `board.py show` in the `board` window | devices on your tailnet, or this Mac alone | yes |
| Alert triage | the same, on port 8898 | the same | yes |

Issue lanes or alert triage with `store` taken out of their lineup keep their board in the run folder, with no comments. With Tailscale it is at `/board.html` on the tailnet address, served with the whole run folder ([SECURITY.md](../../SECURITY.md)); without Tailscale nothing is served, and the `board` window shows it with `board.py show`.

The board shows tickets by state (Taken, Waiting on <your name>, Blocked, Ready to take, In review, Not ready yet, Done), each seat's ticket and how long it has been quiet, report cards per seat and per model, and each PR's review rounds. It reloads every 10 seconds, and restarts itself when the plugin's scripts change. In a terminal: `board.py --run <run folder> show` (`show <id>` for one ticket: its notes, the commit its last `board ran` ran on, and its handoff) and `board.py --run <run folder> cards`. Every `board` verb takes `--seat` and `--run` before or after it, and an unknown flag prints that verb's own usage.

On a Postgres board, every ticket has a comment box. A comment (up to 2000 characters) is saved first and shows at once, without leaving the page, then is sent as one line to the seat holding the ticket, the seat that put it in review, or else the orchestrator. If the seat cannot be messaged, the page says why and the comment stays saved. Seats see a ticket's last 10 comments when they take it.

**Show master board**, at the top of a Postgres board, opens every lane's graded work on one page (`/master`): the models side by side for each type of work, and each piece of work with the orchestrator's grade, its parts and reasons. You can grade a piece yourself, or a whole run at once, with a letter and why. Your grade is half of the total and stays next to the orchestrator's; work nobody else graded has yours alone. A grade of a whole run counts for the plans in it too. Every average counts the total. A grade waits as `not counted yet` until the Mac has copied it from the lane and sent the grades back ([grades from every lane](docker-sandbox-environments/docs/starting.md#grades-from-every-lane)).

Who may post: a board bound to 127.0.0.1 takes comments from that machine only. A board on a tailnet address takes them only from devices signed in as the same tailnet user that runs the board, never from tagged devices. See [the board's Host and Origin rules](../../SECURITY.md#what-these-plugins-do-on-your-machine).

The board follows the open tabs: a watcher (`board.py watch`, started by each launcher) rereads the tabs every 10 seconds, adds new ones, and marks a closed seat that still holds a ticket `SEAT GONE` so the orchestrator can reassign it. It never reads a workspace that another run of the team recorded as its own, and it ends by itself when its run's workspace is closed and another run has opened one with the same title; the launcher starts a watcher again for the next run.

## Recovery and restarts

| What happened | Mac | Issue lanes, alert triage | Linux server |
|---|---|---|---|
| A seat's pane or tab closed | that seat ends; closing the tab ends every seat | that seat ends | that seat ends |
| The Rex app quit | seats keep running | seats keep running | seats keep running |
| The machine rebooted | every seat ends | every seat ends | every seat ends |
| The board, tickets and roster | kept | kept | kept |

The fix is the same everywhere: run the launcher again with the same arguments. It finds the run, starts what is missing, and restarts the board server.

- **Mac:** Rex's server keeps the session when the app quits, so reopen the app and pick `Mac Orchestra`. A pane whose CLI exited is a plain shell, and the launcher sees it as present: press up-arrow and Enter in it to rerun its start line. If the roster lost a seat's block (you closed a pane and opened it again by hand), run `python3 scripts/orchestra.py roster --run <run folder>`.
- **Issue lanes:** seats you restarted by hand get back into the roster with `launch/lanes --roster`.
- **Linux server:** a seat whose CLI exits ends its session; the launcher restarts it into the same run.

A restarted seat is a fresh CLI with an empty conversation. Tell the orchestrator `pick up where we left off`; it reads the board and reassigns. `board.py recover --repo <repo> --since <date>` lists worktrees a dead session left with unfinished work (resolving `origin/HEAD`, else `origin/main`, when `--base` is omitted), so a seat can take one over. To resume a conversation instead, press up-arrow in the seat's own pane to its launch line and add `--resume <session id>` (for Codex, `codex resume`). A Claude resumed in any other shell has no plugin, so no messages, guard or secret hiding. Avoid `claude --continue`: every seat starts in the same directory, so the most recent conversation there is usually another seat's. The orchestrator's conversation is the one most worth resuming, since it holds the plan.

To stop a team, end its Rex session: `rex kill "Mac Orchestra"`, `rex kill lanes` (or `launch/lanes --fresh`, which also starts over in a new run folder), `rex kill triage-lanes`, and on the server `rex -S server kill server`. `rex ls` lists the sessions. Closing the app stops nothing.

## Files

| Path | What it is |
|---|---|
| `launch/mac`, `launch/server`, `launch/server-from-mac`, `launch/lanes`, `launch/alert-triage` | the launchers; each takes `--dry-run` (server-from-mac takes `--check`) |
| `lineups/` | the lineups and rosters above |
| `scripts/orchestra.py` | starts a lineup as windows of one Rex session (`up`); rereads the blocks (`roster`) |
| `scripts/rexcli.py`, `scripts/inbox.py`, `hooks/hooks.json` | the Rex calls; the message inbox and the hooks that deliver it |
| `bin/board`, `bin/team`, `scripts/with-python` | `board.py` and `team.py` on Python 3.14 or newer |
| `scripts/board.py` | the board: add, take, note, put, block, done, reopen, ran, bg, scratch-rm, worktree-rm, norun, hold, release, wrong, handoff, left, round, outcome, regression, backfill, grade, finding, ruling, reassign, size, ready, comment, show, cards, models, recover |
| `scripts/review.py` | the one local review of a ticket's diff before its first push (built-in read-only Sonnet, `review_command`/`review_commands`, and optional `review_fallback` on HTTP 429) |
| `hooks/`, `scripts/shell_commands.py`, `scripts/secrets_hidden.py` | the team-run hooks, for every CLI |
| `scripts/holds.py` | the rules a seat is held by |
| `scripts/checker.py`, `scripts/transcript.py`, `skills/mistakes.toml` | the second AI, how it reads each CLI's sessions, and the mistakes it looks for |
| `hooks/pr_queue.py` | watches the PRs of the repo, and of each other repo a ticket has one in, writes each one GitHub is done with to the board, and tells the orchestrator |
| `scripts/minder.py` | wakes on `<run>/locks/minder.wake` and an adaptive clock to tell seats mistakes, deliver held/queued messages, release cleared `running` holds, and (once started, and never mid-turn) tell the lead tab counts when a seat or ticket is newly on the line (at most every ten minutes when it names no late message and offers its free seats no new ticket), a reply from the user that nobody answered included, running servers and failing models |
| `scripts/wake.py` | the one-letter nudge a writer (a board change, a held or inbox message, a seat ending its turn) sends a watcher that sleeps, over a named pipe at `<run>/locks/<name>.wake`; with no watcher listening it does nothing |
| `scripts/team.py` | the seats: roster, status, assign, send, clear, peek, inbox, log, ledger |
| `scripts/epic.py` | an epic's specs: list, check, questions, status |
| `scripts/board_server.py` | the live board and its comment box |
| `scripts/master_board.py` | the master board: every lane's graded work, and your own grades |
| `scripts/store.py`, `scripts/pg.py`, `scripts/teamrun.py` | the record in files or Postgres, schema migrations, server runs |
| `scripts/human.py` | reads `AGENT_TEAM_HUMAN` |
| `server/` | the Linux server's starter (`rex-start-agents`), the Mac's view (`rex-server-orchestra`) and `setup-db` |
| `schema/` | the Postgres tables |
| `templates/team-run/`, `templates/epic/`, `templates/alert-triage/` | what a new run, an epic and the Alert Triage run start from |
| `commands/`, `skills/` | the slash commands, and the skills by who reads them; `skills/roles.toml` and `scripts/roles.py` say which |
| `se.toml` | how the team runs, for trace-to-skill: its seats, messaging, how each CLI loads the plugin, and how a run is saved (see Team evals) |

## Team evals (se.toml)

The [User and Organization Model replay](../../evals/task_rex-agent-team_avddxkym/SETUP.md) runs the sprint against isolated services. Run `./start.sh --setup` to fetch the pinned private inputs and build the lane, services and separate grader locally. The launcher builds the grader wheel from the configured Harbor fork’s default branch. Check the disposable world with `./start.sh --preflight` before launching the team. This checks Pi’s credential lookup and parses Open Code Review options without a paid request. [Compare the local jobs with their source workflows](../../evals/task_rex-agent-team_avddxkym/SETUP.md#compare-automation-with-the-opening-commit).

[Follow a running trial](../../evals/task_rex-agent-team_avddxkym/README.md#watch-a-running-trial) in `jobs/<job>/<trial>/live/combined.log`. The same directory holds separate logs for each active seat and the environment.

For a local User Model trial, [swap model IDs](../../evals/task_rex-agent-team_avddxkym/README.md#swap-a-model-for-one-local-configuration) across the team and Open Code Review in the task’s `.env`. With no judge set, the startup and User Model evals grade with Claude Code on `claude-opus-5-5` through the team's proxy, on that account; set `REWARDKIT_JUDGE` and `REWARDKIT_MODEL` in the same `.env` to use another. Configure local rehearsal waits with [REX_REHEARSAL_TIMEOUT_SECONDS](../../evals/task_rex-agent-team_avddxkym/task/REHEARSAL.md#readiness-and-recovery).

The [source-built opening rehearsal](../../evals/task_rex-agent-team_avddxkym/task/REHEARSAL.md) builds a native lane and one shared services container from the task. The optional review worker reads the diff with shell access disabled. CI publishes a final report after the lane confirms the status. Use the fetched inputs to test Git, Linear, the two Postgres instances, application migrations, organization creation, Temporal and Rex messaging without a model login. The Git checkout omits the captured data. Use `rehearse.py --ci-logs ../ci-logs` to open the worker and run focused CI on pushed PR revisions. Add `--review-model` with a Codex model to opt into paid, revision-specific Open Code Review. This also enables local rollout of published, merged revisions through Release, Migrate database and Deploy. Successful local rollouts save a private Git bundle and database dump under the release report directory. Live launches run these services alongside the native lane.

For a [two-way delivery check](../../evals/task_rex-agent-team_avddxkym/task/REHEARSAL.md#check-a-two-way-delivery-after-teardown), replay a dedicated control after removing the containers. The verifier lists delivery coverage by configured seat in `evidence.txt`. For unattended trials, keep the [private world archive](../../evals/task_rex-agent-team_avddxkym/task/REHEARSAL.md#replay-a-private-trial) with the job. It includes Git content, worktree edits and application data. Use `--worker NAME` on the control to exercise another member’s input route.

The [startup roll call](../../evals/task_rex-agent-team_58ducgv3/README.md) starts all eleven seats on a Rex lane and waits for ten pongs. Each published eval has its own directory under `evals/`. Its `task/` contains the runnable snapshot, `gate.json` records the audit, and `jobs/` holds results for that task. Run `./start.sh --help` for options before setup. Copy `.env.example` to `.env` and follow the [setup instructions](../../evals/task_rex-agent-team_58ducgv3/task/README.md). Run `./start.sh --setup`, `./start.sh --check` and `./start.sh --dry-run` to install the locked runtime with uv, check the CLI API proxy and validate the job before starting agents. Setup builds the images for the chip Docker runs on; `task/build.py --platform` builds for another. The seats have a network; `network_mode` under `[environment]` in `task/task.toml` sets it. `cpus` and `memory_mb` there are the limits of the team's hub, 4 CPUs and 8 GB, which are also the lane's. With a review running, a run's limits add up to 20 GB, so give Docker at least that much memory where you can. Each run saves an ATIF file for each seat at `agent/<seat>/trajectory.json` in its trial's folder.

`se.toml` tells trace-to-skill how this team runs, so it can take in a lane's saved runs and run the team in containers for a team eval (trace-to-skill MAC evals, run by the team harness). Nothing in the plugin reads it. The format is trace-to-skill's `docs/team-plugins.md`; check the file with `python -m trace_to_skill.se_manifest se.toml`. Every line copies what a lane does:

- `[team] roster`: the seats are `lineups/mac-roster.json`'s orchestrator and seats (`agent1` to `agent10` in roster order), read into members at intake, so a roster change reaches evals with nothing copied into `se.toml`.
- `[team.bus]`: every seat replies with `team send orchestrator "<line>"`, and an idle seat is typed to.
- `[team.load.<cli>]`: `setup` from `docker-sandbox-environments/lane.dockerfile`, `wrap` and `args` from `scripts/orchestra.py` (`trust_flags`, `guarded`). `install` downloads a CLI when its image is built: the lineup's `cursor-agent` is Grok's unified build started by its Cursor name, so the name alone would install Cursor's own CLI. Each `install` names the version `lane.dockerfile` installs (Claude `2.1.354`, Codex `0.179.0`, Grok `2.0.25`, Pi `1.10.0`), so an eval runs the CLIs a lane does, and `tests/test_lane.py` fails when the two differ; to upgrade a CLI, raise its version in both. Antigravity's installer takes no version, so a lane and an eval both install its newest (Harbor's installer, with no `install` line). Pi's `args` load the team's hooks (`-e hooks/pi.ts`), as `guarded` does. A seat's `setup` has no internet. For Grok and Pi it runs `docker-sandbox-environments/bin/seat-proxy`, which points them at the team's model proxy as `lane-proxy` does on a lane. A Grok seat reads the skills from `~/.agents/skills` and installs the plugin for its commands (`/start-team` and the rest), with the installed copy's Claude hooks removed: the launcher writes Grok its own hook file.
- `[runs]`: the lane script's teardown saves each run as `<lane>/<date>-<time>-<id>/` under `LANE_SAVED`, moved into place whole with `run.json` in it, so `run.json` marks a run done.

## Troubleshooting

| What you see | Why | What to do |
|---|---|---|
| `did not finish` from `team.py clear`, exit 1 | Codex's `/new` and Antigravity's `/clear` open a menu; `clear` presses Enter on it once, and only when the row it wants is highlighted at the end of the screen | `team.py peek <seat>`, then pick the row yourself |
| `not on PATH: cursor-agent` | the roster names a CLI this machine lacks | [drop it](#drop-a-cli-you-dont-have) |
| `<seat> runs '<old>', the lineup asks for '<new>'` | the roster changed under a running seat | restart that seat ([above](#change-a-model)) |
| `is Postgres set up? ...` | the database is down or missing | `launch/mac --setup-db` or `launch/server --setup-db` |
| `port 8897 is taken by another program; set board_port in the lineup` | something else holds the port | change `board_port`, close the `board` tab, run the launcher |
| `board: not served (tailscale ...)` on the server | Tailscale is down; the seats still start | bring Tailscale up, run the launcher again |
| Two lanes sessions | a session from an earlier lineup or prefix is still running | `rex ls`, end it with `rex kill <label>`, then start |
| "The server did not return an orchestrator tab first." | the server's clone is old or missing | pull the clone at `host_repo` on the server |
| "The agent registry changed during refresh" | two starts ran at once | run it again |
| A slash command or a Claude seat's hooks act like an older version | the installed plugin is older than your clone, or the seat started before the update | update it from `/plugin`, then end the seat and start it again; on a server, see [Updating the server](docs/server.md#updating-the-server) |
| A Codex, Grok, Pi or Antigravity seat's hooks act like an older version | the seat started before the clone was pulled | pull the clone, then end the seat and start it again |

## Tests

```
uv run --with pytest pytest -q tests
```

Run it in this folder (and in `../rex-issue-lanes`). The tests put a fake `rex` (and `scp` and `gh`) first on `PATH`, so nothing reaches a real terminal or GitHub. The Postgres tests make a throwaway cluster and skip when no Postgres server is installed.

## Run the frozen team evaluations

See [the evaluation directory](../../evals/README.md). Each eval freezes its own plugin, roster, instructions, inputs and grader. From the eval folder, run `./start.sh --setup` and configure the local `.env` before starting a live team with `./start.sh`.
