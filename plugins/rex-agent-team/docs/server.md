# The Linux server

On a Linux machine the team runs as one Rex session, `server`, with a window per seat: an `orchestrator`, then `agent1` to `agent10` from `lineups/server-roster.json`, and a `board` window. The Rex server on that machine keeps the session running when the app closes or the ssh link drops, so you can start the team from the server, look in from the Mac, and come back later. The team's record (board, comments, ledger, logbook, messages, seats, the orchestrator's notes) lives in a local Postgres database and rolls from run to run. A live board is served on the server's tailnet address, so the Mac can open it too.

Paths below are relative to the `rex-agent-team` folder of your clone of the repo at `~/Projects/rex-agent-teams`, so start with `cd ~/Projects/rex-agent-teams/plugins/rex-agent-team`. That clone location is what the Mac expects (`host_repo` in `lineups/server.json`); put it elsewhere and change `host_repo` to match.

## Set up (once per machine)

1. Install what the scripts call:
   - Debian or Ubuntu, with `sudo` (the database setup uses `apt-get` and Postgres's cluster tools)
   - `jq`, `git`, `gh`, `rg` (`apt-get install ripgrep`), `python3` 3.14 or newer first on the PATH, `zsh` at `/usr/bin/zsh`
   - `tailscale`, signed in, for the board
   - the agent CLIs the roster names: `claude`, `codex`, `agy`, `cursor-agent`, `pi`
2. Install a Rex server on it. From the Mac:
   ```
   rex server install ssh://server --label server
   ```
   This sets Rex up on the box (systemd, started at boot) and adds it to your Rex hosts as `server`, the name the Mac app and `rex -S server` use. `launch/server-from-mac` adds the host itself when it is missing (`rex hosts add server ssh://server`), but the server must already run. The `rex` binary must be on the PATH of a non-interactive ssh login, or in `~/.local/bin` (the launcher adds that); `TEAM_REX` names another path.
3. Install rex-agent-team and rex-issue-lanes in Claude Code on the server, from the clone at `host_repo` (here the default):
   ```
   claude plugin marketplace add ~/Projects/rex-agent-teams
   claude plugin install rex-agent-team@rex-agent-teams
   claude plugin install rex-issue-lanes@rex-agent-teams
   ```
   The orchestrator's slash commands come from them, and so do the hooks and skills of every Claude Code seat. Codex, Grok, Pi and Antigravity seats take their hooks from the clone. To update later, see [Updating the server](#updating-the-server). Each Claude seat is also started with `--plugin-dir <host_repo>/plugins/rex-agent-team`, which loads the hooks that deliver messages between seats; with the plugin installed too, Claude Code keeps one copy.
4. Set up the database:
   ```
   launch/server --setup-db
   ```
   This installs the `postgresql` package if no server is installed, with the package's default cluster turned off, so port 5432 stays free for any Postgres you already run. It then makes a cluster `agent_team` on `localhost:5433`, a role for your user with peer login over the local socket (no password anywhere), the database `rex_agent_team`, and the tables in `schema/`. It checks before each step and prints "already" for steps it finds done, so it is safe to run again. Run it after any pull that adds a file to `schema/`.

   `AGENT_TEAM_PG_PORT` picks another port. If you use it, change `store` in `lineups/server.json` to the same port.
5. Check:
   ```
   launch/server --dry-run ~/Projects/my-repo
   ```
   This prints whether a new run would start or which run it would reconnect to, the board's URL, and what each seat would do. It changes nothing.

## Start or reconnect

**On the server**:

```
launch/server ~/Projects/my-repo
```

The directory is where new seats start (default: your home folder). The launcher opens the board with `rex open` (on the machine of the Rex app you are using; `xdg-open` on this desktop when that fails). It opens no terminal windows: the team is a session of the server's Rex server, so look at it in the Rex app (`rex hosts add` the box on the Mac, then pick the session `server`). `--cmux` and `--tmux` are still accepted and ignored.

**From the Mac**, see [the Mac's view of the server](#the-macs-view-of-the-server) below.

Both do the same thing on the server:

- **No seat is running:** a new run. Its id is the local start time (`YYYY-MM-DD-HHMM`, with `-b`, `-c`, ... added when taken). Its scratch folder, `~/.local/state/rex-agent-team/server/runs/<id>`, holds `store.json`, `lineup.json`, `msgs/`, and the filled-in `brief.md` and `team.toml`. `AGENT_TEAM_STATE` moves the state folder.
- **Seats are running:** Rex has no per-session options, so each window's run is kept in the registry (`launches` in `~/.local/state/rex-agent-team/server/agents.json`: for each block its seat, start directory, run and what it was launched with). The launcher reconnects to that run and starts only the missing seats, into the same run. A running window with no such record was started some other way; the launcher reports it and leaves it out.
- **Every time:** the seats' blocks are written to the database (`seats`) and to that registry, which the orchestrator messages from. The window `board` serves the live board; it is restarted only when the run changes.

Every seat's launch line is typed into a fresh shell in its window, so the CLI runs in the shell and up-arrow plus Enter restarts it. The line exports `TEAM_TRANSPORT=rex` (the hooks that deliver messages do nothing without it), then `TEAM_SEAT` and `TEAM_RUN`, so `board.py` and `team.py` need no flags inside the seat. In bash and zsh, a Claude seat's line first defines a shell function that adds `--plugin-dir <plugin>` to any `claude` typed without it, in place of an alias of that name, so a bare `claude --resume` in that window keeps the plugin. Every seat also starts with the guard that keeps it to the team's rules, as on the Mac. When a seat's CLI exits, its shell stays at the prompt; run the launcher again and it closes that window and starts the seat again into the same run.

`AGENT_TEAM_SERVER_LINEUP` points the launcher at another lineup file. `ORCHESTRA_REGISTRY` overrides the registry path and `TEAM_REX` the `rex` command.

## The Mac's view of the server

On the Mac, in any terminal:

```
launch/server-from-mac --check
launch/server-from-mac --directory ~/Projects/my-repo
```

The Mac runs the plugin's scripts from the clone on the server over ssh, so nothing is installed on either machine, and drives the server's Rex with `rex -S server`. It needs:

- **An ssh route.** The Mac connects to the ssh host named by `ssh_host` in `lineups/server.json` (default `server`) with `BatchMode`, so key login must work without a prompt. A `Host server` block in `~/.ssh/config` is the simplest way.
- **A Rex host of the same name** (`rex server install ssh://server --label server`, or `rex hosts add server ssh://server`).
- **The clone on the server** at `host_repo` (default `~/Projects/rex-agent-teams`), with Tailscale on both machines for the board.
- **The plugins installed in Claude Code on the server**, from that clone ([Set up](#set-up-once-per-machine), step 3).


`--check` tests the ssh route and the Rex route, prints how many seats the server's lineup has and the board URL, and starts nothing on either machine.

Without `--check`, the Mac adds the Rex host if it is missing, has the server start or refresh the seats (the same `rex-start-agents` as above), then asks the Rex app to show the session (`rex -C <app> do session.select`) and opens the board with `rex open`. Both need the app's Remote Control setting on; when the app refuses, the script prints the session to pick by hand and the board URL. `--directory` is a path on the server: new seats start there, and a running seat with no window in that directory gets one. Re-running opens nothing twice: the session is the same one.

To keep your own settings out of the shipped file, point `AGENT_TEAM_SERVER_LINEUP` on the Mac at a copy. The Mac reads only `ssh_host`, `host_repo` and `host_lineup` from it. `host_lineup` names a lineup file on the server (a `~` there expands on the server), which the server's scripts then use in place of their own `lineups/server.json`.

## Updating the server

A new version reaches the server's seats in three steps, run on the server. Pulling the clone alone updates the scripts but leaves Claude Code seats on the old hooks and skills.

1. Pull the clone at `host_repo` (here the default) and update the plugins installed from it:
   ```
   cd ~/Projects/rex-agent-teams && git pull --ff-only
   claude plugin marketplace update rex-agent-teams
   claude plugin update rex-agent-team@rex-agent-teams
   claude plugin update rex-issue-lanes@rex-agent-teams
   ```
   `claude plugin list` shows the installed versions; they should match `version` in the clone's `plugins/*/.claude-plugin/plugin.json`.
2. End the running seats ([Stop](#stop)). A seat keeps the hooks and skills it started with, whatever its CLI, and the launcher starts only the seats that are missing, so a seat left running stays on the old version.
3. Run the launcher again.

## Two teams on one server

A big server can run two teams at once, for example one on a product repo and one on a datasets repo, each with its own work source. The second team is a second lineup, which differs from the first in three keys:

| Key | `lineups/server.json` | `lineups/server-b.json` |
|---|---|---|
| `lineup` (the team: its run folders, its rows in the database, its registry) | `server` | `server-b` |
| `sessions` (the prefix of its Rex session's label) | none: the session is `server` | `b-`: the session is `b-server-b` |
| `board_port` | 8897 | 8896 |

The seats keep their names (`orchestrator`, `agent1`, ...) inside each team, so messages and the board work the same in both. Start the second team with its lineup, on the server or from the Mac:

```
AGENT_TEAM_SERVER_LINEUP=$PWD/lineups/server-b.json launch/server ~/Projects/other-repo
AGENT_TEAM_SERVER_LINEUP=~/Projects/rex-agent-teams/plugins/rex-agent-team/lineups/server-b.json launch/server-from-mac --directory ~/Projects/other-repo
```

Copy `server-b.json` and rename it for what the team does (`lineup`, `sessions`). Give it its own roster file if the two teams should not share models. Size the two rosters together against the machine: two teams run twice the agents.

## Kick off the work

In the orchestrator seat:

```
/rex-agent-team:start-backlog                                        # a brief.md from the lineup's templates is the work
/rex-agent-team:start-backlog https://linear.app/<workspace>/project/<project>   # a Linear project's open issues
/rex-agent-team:start-backlog ENG-42                                 # one Linear issue
/rex-agent-team:start-backlog https://github.com/<owner>/<repo>/issues/123
/rex-agent-team:start-backlog <owner>/<repo>#123
/rex-agent-team:start-backlog 123                                    # needs handoff_repo in the run's team.toml
```

The command shows the seats, the tickets carried over from earlier runs, what each seat last worked on and the orchestrator's notes, then takes the issue or the brief as the run's work. The brief is `templates/team-run/brief.md`, filled in for the run. It holds the seats' rules and no work; a lineup's `templates` folder replaces it with your own, which can name the work.

## The board

The board is at `http://<the server's tailnet name>:8897/`; `launch/server --dry-run` prints the exact URL. It is bound to the server's tailnet address only, so any device on your tailnet that can reach the server can read it, and nothing outside the tailnet can. It refuses a request that names any host other than its own address or tailnet name.

Each page load is drawn fresh from the database, and the page draws itself again every 10 seconds. It shows the tickets by state, each seat's ticket and how long it has been quiet, and the report cards (grades by seat and by model). `/board.md` serves the same content as markdown. In a terminal: `board.py show` and `board.py cards`.

### Comments

Every ticket has a comments line (`add a comment`, or `N comments`). A comment is up to 2000 characters, line breaks kept. It is saved to the database and shows in the list at once, so you can go on to the next ticket; then it is sent with `team.py send` to one seat: the seat holding the ticket; for a ticket in review, the seat that put it there; otherwise the orchestrator. It arrives as one line:

```
[from user] The user commented on T12 (<title>): <the comment, cut at 300 characters> · all of it: board.py comments T12
```

With `AGENT_TEAM_HUMAN=Sam` it reads `[from sam] Sam commented on ...`. Set that variable in `~/.zshenv` (or `~/.zprofile`): the seats and the board window are shells Rex starts for you, and those files are the ones every zsh reads.

If the seat cannot take the message (a busy seat that is not Claude Code is never typed into), the page says `agent7 was not messaged: ...` and the comment stays saved. Seats see a ticket's last 10 comments when they take it, and `board.py comments T12` prints them all. From a terminal on the server, `board.py --run <run folder> --seat user comment T12 "<text>"` records one without messaging anyone (use your own seat if you set `AGENT_TEAM_HUMAN`).

**Who may post.** The server takes a comment only from a device signed in to the tailnet as the same user that runs the board (checked with `tailscale whois`), never from a tagged device, and only when the request's Host and Origin are the board's own address or tailnet name. That last check stops another website open in your browser from posting.

### After pulling a board change

The launcher restarts the board server only when the run changes, so new board code needs one manual restart:

```
launch/server --setup-db                   # applies any new schema file
rex window close -s server board           # the old board server; the seats keep running
launch/server                              # starts the board again
```

## Ask the database

```
psql "postgresql:///rex_agent_team?port=5433"
```

```sql
-- what each seat last did
select distinct on (body->>'by') body->>'by' seat, body->>'id' ticket, body->>'op' op, body->>'ts' at
from events where team = 'server' order by body->>'by', n desc;

-- grades per model, across every run
select g->>'model' model, g->>'grade' grade, count(*)
from grades, jsonb_array_elements(results) g where team = 'server' and not g ? 'replaced' group by 1, 2 order by 1, 2;

-- why one ticket got its grade
select jsonb_pretty(results) from grades where team = 'server' and ticket = 'T12';

-- every comment on one ticket
select ts, by, body from comments where team = 'server' and ticket = 'T12' order by n;

-- the runs, newest first
select id, started, scratch from runs where team = 'server' order by started desc;
```

The team name is the lineup's `lineup` value (`server` here, `mac` on the Mac). Tables: `runs`; `seats` (one row per seat, with its run, model, command and Rex block); `events` (board events, the same JSON a file run keeps in `tickets.jsonl`); `ledger`; `messages`; `logbook`; `notes` (free form, for the orchestrator); `comments`; and `sessions` (each CLI session a seat started, so its saved log can be matched to the seat).

## Change a model

Edit `lineups/server-roster.json` (see the README's [Lineups and rosters](../README.md#lineups-and-rosters)). A running seat keeps the model it started with. To switch it, close its window and run the launcher again; only that seat restarts, and it joins the same run:

```
rex window close -s server agent4
launch/server ~/Projects/my-repo
```

A seat you delete from the roster leaves the registry on the next start, but its window keeps running until you close it.

## Stop

Close each seat with `rex window close -s server <seat>`, and the board with `rex window close -s server board`. `rex kill server` ends the whole session. The record stays in the database: the next launch starts a new run, and the open tickets are still on the board.

## When it goes wrong

- **`is Postgres set up? run launch/server --setup-db ...`:** the database is down or missing. Run `launch/server --setup-db`; `pg_lsclusters` shows the cluster.
- **`board: not served (tailscale ...)`:** Tailscale is down or has no IPv4 address. The seats still start. Bring Tailscale up and run the launcher again.
- **`<seat>: started outside the plugin; left alone`:** a window with that seat's name has no record in the registry (it was made by hand, or the registry was deleted). Close it (`rex window close -s server <seat>`) and run the launcher again.
- **`No live Rex window for: <seats>`:** a seat's window is gone. Run the launcher again; if it repeats, `rex ls` and `rex session inspect server` show what is there.
- **A seat sits at a shell prompt:** its CLI exited. Run the launcher again: it closes that window and starts the seat into the same run. The `process` method of its block (`rex block call -b <block> process`) is what tells running from exited.
- **`rex not found`:** the `rex` binary is not on the ssh PATH. Put it in `~/.local/bin`, or set `TEAM_REX`.
- **The board does not load on the Mac:** check `tailscale status` on both machines, then look at the `board` window in the session (`rex capture -s server -b <block>`, or open it in the app) for the board server's error.
- **`launch/server-from-mac` says to pick the session by hand:** the Rex app refused (Remote Control is off) or more than one app is connected. Choose the session `server` on the host `server` in the app.
