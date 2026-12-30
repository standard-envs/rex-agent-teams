# rex-agent-teams

[![CodeRabbit Pull Request Reviews](https://img.shields.io/coderabbit/prs/github/standard-envs/rex-agent-teams?utm_source=oss&utm_medium=github&utm_campaign=standard-envs%2Frex-agent-teams&labelColor=171717&color=FF570A&link=https%3A%2F%2Fcoderabbit.ai&label=CodeRabbit+Reviews)](https://coderabbit.ai)

Run a whole team of coding agents in the [Rex](https://superlogical.com/rex) terminal, on your Mac, on a Linux server, or in throwaway lanes in the cloud or on a machine of yours, and watch every one of them work from the Rex app.

One agent is the orchestrator: it hands out the tickets, checks the work and merges the PRs. The others are seats, any mix of Claude Code, Codex, Antigravity, Grok and Pi, each in its own Rex terminal. They share a board, send each other messages, and leave a record of the run. The orchestrator grades each agent, so you can see which model does what best.

![A team at work in Rex: the orchestrator on the left, ten seats beside it, and the cloud lanes in the sidebar](docs/images/team-in-rex.png)

## Where a team runs

| | Where the agents run | Use it for | Start here |
|---|---|---|---|
| **Cloud lanes** | A VM per team, one repo in each, in Docker's cloud or on the [sandbox service](plugins/rex-agent-team/docker-sandbox-environments/README.md#sandbox-service) | Many teams at once, with no agents running on your Mac. A finished team ends its own lane, and your Mac keeps its logs | [Cloud lanes](plugins/rex-agent-team/docker-sandbox-environments/README.md) |
| **Lanes on your own machine** | The same VM, or a [plain Docker container](plugins/rex-agent-team/docker-sandbox-environments/docs/own-machine.md#plain-docker-containers), on a Linux machine of yours or a Mac | The same as cloud lanes, with no credits and no time limit | [Lanes on a machine of your own](plugins/rex-agent-team/docker-sandbox-environments/docs/own-machine.md) |
| **Mac** | Panes of one Rex tab | One large change, on your own machine | [Quick start](#quick-start-a-team-on-one-large-change-one-mac) |
| **Linux server** | A Rex session on the server | A team that keeps going while your Mac sleeps | [Server setup](plugins/rex-agent-team/docs/server.md) |
| **Issue lanes** | A Rex session on your Mac | A queue of GitHub issues, one agent per issue | [Quick start](#quick-start-issue-lanes-one-mac) |

## What's in it

| Plugin | What it does |
|---|---|
| [`rex-agent-team`](plugins/rex-agent-team) | Plans a large change as an epic of one-PR specs (question-and-answer rounds, a recommendation on every question), then builds it with a team of seats. Seats run in Rex on a Mac, on a Linux server, or in a cloud lane. Includes the board, report cards, messages, questions in Slack and recovery tools. |
| [`rex-issue-lanes`](plugins/rex-issue-lanes) | Carries GitHub issues to ready-to-merge PRs, one issue per lane, each lane a window of one Rex session, `lanes`, on one Mac. Lanes check that the issue still happens, plan, build, open the PR and carry it through review. They never merge. |

The seats can be any mix of Claude Code, Codex, Antigravity (`agy`), Cursor's agent (`cursor-agent`), Grok and pi. Each seat's model and command come from a roster file you edit.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/overview-dark.webp">
  <img alt="Your Mac starts a team in a VM in Docker's cloud. The team works with Linear, GitHub and the AI models, its logs are saved on your Mac, and what they teach goes into the next team." src="docs/images/overview.webp">
</picture>

This is a team in Docker's cloud. **[Architecture](docs/architecture.md)** has the rest: what is inside a lane, how an issue becomes a merged pull request, and where your keys are.

- A **lineup** names the machine, the roster and where the run's record lives. A **roster** lists each seat's CLI, model, reasoning level and start command.
- Every seat starts with `TEAM_TRANSPORT=rex`, `TEAM_SEAT` and `TEAM_RUN` set. Seats take and put back tickets with `board.py`, and message each other with `team.py send`. A message is a file in the run's inbox, and the plugin's hooks hand it to the Claude seat.
- The **board** is a page drawn from the run's record on every request. It shows each seat's ticket, how long since its last update, and report cards per seat and per model. On a Postgres run, every ticket has a comment box, and a comment is delivered to the seat holding that ticket.
- When the orchestrator is blocked on you, it can ask **in Slack**, and your reply in the thread goes on the ticket. [Slack](plugins/rex-agent-team/docs/slack.md) has the setup.
- Every finished ticket gets a **grade**, with what happened and what the model did well and badly, in the orchestrator's own words. Your Mac adds up the lanes, so the next orchestrator sees how each model has done in all of them.
- A run folder keeps the brief, the messages, the plans and the logbook, so a dead session can be restarted into the same run and a lost worktree can be recovered.

## A second AI checks every seat

While a seat works, a second AI reads what it said against what it actually ran, and calls out each mistake: tests it says pass and never ran, a change it says works and never tried, a "ready" that isn't, a fact the log contradicts, feedback ignored, a secret shown. It starts on its own when a seat commits, pushes, opens a PR or ends its turn, and runs in the background, so the seat never waits.

Haiku makes each call. A call counts only if the line it quotes is really in the session, and Sonnet, reading far more of the session, agrees it stands. The seat is warned at once and stays flagged on the board until it answers. A seat that makes the same kind of mistake again is reported to the orchestrator too. A real one, from a cloud lane:

> **wrong-fact:** The seat reported that the pre-push hook selected 3 Python tests and they were all green, but the hook's own printed selection said "2 test targets in all", and the only result shown is 99 passed for those two files. Nothing in the log shows the third file ran.
>
> **Do now:** report the hook's selection as it appeared, and say the third test's result was not shown.

The second AI only warns. It doesn't stop anyone. The guard does that: it refuses dangerous commands, holds a seat that breaks a rule until it fixes it, and lets `gh pr merge` through only for a commit that passed `board ready`. [The second AI](plugins/rex-agent-team/README.md#the-second-ai) and [Holds](plugins/rex-agent-team/README.md#holds) have the details, and [`mistakes.toml`](plugins/rex-agent-team/skills/mistakes.toml) lists every kind of mistake it looks for.

## Requirements

- [Rex](https://superlogical.com/rex), with its `rex` command on your PATH: the Mac app for the Mac and issue-lanes setups, and Rex's server on the Linux machine for the server setup.
- Python 3.14 or newer. The scripts use only the standard library.
- Postgres (the `psql` client, plus a server where the run's record lives) for the board's comment boxes and the server setup. Without a `store` in the lineup, a run keeps its record in files.
- `git` and the GitHub CLI `gh`, signed in.
- The agent CLIs your roster names. Drop the seats for any CLI you don't have.
- [Tailscale](https://tailscale.com), only if you want to open the board from another machine.
- A Slack workspace, only if you want the orchestrator's questions there.

## Install

On each Mac that runs a team, with [Rex](https://superlogical.com/rex) installed and its `rex` command on your PATH:

1. `git clone https://github.com/standard-envs/rex-agent-teams`. The quick starts below run the launchers from the clone's root.
2. Install the plugins in Claude Code from that clone, which is its own marketplace, `rex-agent-teams`:
   ```
   /plugin marketplace add <path to your clone>
   /plugin install rex-agent-team@rex-agent-teams
   /plugin install rex-issue-lanes@rex-agent-teams
   ```
   The Mac team works without this: the launcher starts every Claude seat with `--plugin-dir` pointing at the clone's `plugins/rex-agent-team`, so its slash commands and message hooks load anyway. The issue lanes need `rex-issue-lanes` installed for `/rex-issue-lanes:start-team`.

   The original `agent-team` and `issue-lanes` plugins can stay installed beside these. Each set keeps its own state folder, database and board ports, and the Rex plugin's hooks do nothing outside a seat started with `TEAM_TRANSPORT=rex`.

   To skip the launchers, start a team from Claude Code instead: `/rex-agent-team:orchestra` or `/rex-issue-lanes:lanes`.

To update, pull the clone and update both plugins (`/plugin`, or `claude plugin marketplace update rex-agent-teams` then `claude plugin update rex-agent-team@rex-agent-teams` and `claude plugin update rex-issue-lanes@rex-agent-teams`). Claude Code seats load the installed plugins when they start, Codex, Grok, Pi and Antigravity seats load their hooks from the clone, and the launchers start only missing seats, so stop the running team first, then start it again. A Linux server needs the same, on the server; see [the server guide](plugins/rex-agent-team/docs/server.md#updating-the-server).

## Start a team

For a cloud lane, run `./lane up billing owner/repo` from `plugins/rex-agent-team/docker-sandbox-environments` on your Mac. Docker is the default. To use the [sandbox service](plugins/rex-agent-team/docker-sandbox-environments/README.md#sandbox-service), set `LANE_CLOUD=se` for each lane command and use the name the service returns.

Each team is one lineup file and one launcher. Teams with different sessions and board ports run side by side on the same machine. Run the launcher in a Rex terminal, from the root of your clone, then type the command in the team's `orchestrator` terminal:

| Team | Lineup | Rex session | Board | In the orchestrator tab |
|---|---|---|---|---|
| Mac | `rex-agent-team/lineups/mac.json` | `Mac Orchestra` | `127.0.0.1:8897` | `/rex-agent-team:start-team` |
| MacB, a second Mac team | `rex-agent-team/lineups/mac-b.json` | `Mac B` | `127.0.0.1:8895` | `/rex-agent-team:start-team` |
| Issue lanes | `rex-issue-lanes/lineups/lanes.json` | `lanes` | tailnet, port 8899 | `/rex-issue-lanes:start-team` |
| Alert triage | `rex-agent-team/lineups/alert-triage.json` | `triage-lanes` | tailnet, port 8898 | `/rex-issue-lanes:start-team`, naming its lineup (below) |
| Linux server | `rex-agent-team/lineups/server.json` | `server` | tailnet, port 8897 | `/rex-agent-team:start-backlog` |
| Linux server B | `rex-agent-team/lineups/server-b.json` | `b-server-b` | tailnet, port 8896 | `/rex-agent-team:start-backlog` |

Every Mac team keeps its record in Postgres, in the database its lineup's `store` names. Run `plugins/rex-agent-team/launch/mac --setup-db` once before the first start of the Mac team, issue lanes or alert triage: it makes the `rex_agent_team` database they share. MacB has its own, `rex_agent_team_b`, made by its own `--setup-db` (below).

```
# Mac
plugins/rex-agent-team/launch/mac ~/Projects/my-repo

# MacB: the Mac launcher pointed at the second lineup (its own database, so --setup-db once)
AGENT_TEAM_MAC_LINEUP=plugins/rex-agent-team/lineups/mac-b.json plugins/rex-agent-team/launch/mac --setup-db
AGENT_TEAM_MAC_LINEUP=plugins/rex-agent-team/lineups/mac-b.json plugins/rex-agent-team/launch/mac ~/Projects/my-repo

# Issue lanes
plugins/rex-agent-team/launch/lanes --dir ~/Projects/my-repo

# Alert triage (write "The job" in plugins/rex-agent-team/templates/alert-triage/brief.md first)
plugins/rex-agent-team/launch/alert-triage --dir ~/Projects/my-repo
# then, in its orchestrator tab, name the lineup, or start-team picks up the issue lanes instead:
#   /rex-issue-lanes:start-team lineup <clone>/plugins/rex-agent-team/lineups/alert-triage.json, <what to triage>

# Linux server, on the server (or plugins/rex-agent-team/launch/server-from-mac from the Mac)
plugins/rex-agent-team/launch/server ~/Projects/my-repo

# Linux server B, on the server
AGENT_TEAM_SERVER_LINEUP=plugins/rex-agent-team/lineups/server-b.json plugins/rex-agent-team/launch/server ~/Projects/my-repo
```

Every launcher takes `--dry-run`, which shows what would start and starts nothing. Running a launcher again tops up its team: it reopens missing tabs and starts only the seats that are gone. To run a team of your own, copy a lineup and give it a new `lineup` name, `workspace` and `board_port` (and a new `store` or `sessions` prefix where the lineup has one), then point the launcher at it the same way. The `lineup` name is the team's identity in the record and the server's registry, so two teams that share it share their tickets and messages.

## Quick start: a team on one large change (one Mac)

In a terminal on the Mac, from the root of your clone:

1. Edit `plugins/rex-agent-team/lineups/mac-roster.json` so it lists only the CLIs and models you have.
2. Once per Mac, install Postgres and create the run database. To keep the record in files instead, see [running on files](plugins/rex-agent-team/docs/mac.md#running-on-files-instead).
   ```
   brew install postgresql@18 && brew link --force postgresql@18 && brew services start postgresql@18
   plugins/rex-agent-team/launch/mac --setup-db
   ```
3. See what would start, then start it:
   ```
   plugins/rex-agent-team/launch/mac --dry-run ~/Projects/my-repo   # the tabs and the board URL; starts nothing
   plugins/rex-agent-team/launch/mac ~/Projects/my-repo             # start, or top up a running team
   ```
4. In the Rex app, pick the `Mac Orchestra` session. In its `orchestrator` pane, run `/rex-agent-team:start-team` and say what you want built. The board is `http://127.0.0.1:8897/` in your browser.

## Quick start: a team in the cloud

Each lane is a cloud VM with one repo and the whole team, watched from the Mac's Rex app: [cloud lanes](plugins/rex-agent-team/docker-sandbox-environments/README.md). [Every lane command](plugins/rex-agent-team/docker-sandbox-environments/docs/commands.md) is on one page, ready to copy, for the cloud and for a Linux machine of yours.

## Quick start: issue lanes (one Mac)

In a terminal on the Mac, from the root of your clone:

1. Edit `plugins/rex-issue-lanes/lineups/lanes-roster.json` so it lists only the CLIs and models you have.
2. See what would start, then start it:
   ```
   plugins/rex-agent-team/launch/lanes --dry-run --dir ~/Projects/my-repo   # each seat's command; starts nothing
   plugins/rex-agent-team/launch/lanes --dir ~/Projects/my-repo             # start, or reopen missing tabs
   ```
3. In the Rex app, pick the `lanes` session. In its `orchestrator` tab, run `/rex-issue-lanes:start-team` and say which issues to work, for example `/rex-issue-lanes:start-team work the bugs label`.

Set `AGENT_TEAM_HUMAN` to your name so the board says "Waiting on Sam" instead of "Waiting on the user".

The [agent-team README](plugins/rex-agent-team/README.md) covers the Linux server team, alert triage, lineups and rosters, the board, and recovery. The [issue-lanes README](plugins/rex-issue-lanes/README.md) covers the issue lanes.

## Settings

Settings are plain environment variables, all optional. [.env.example](.env.example) lists every one with its default. Nothing reads that file, so copy the lines you want into `~/.zshenv`, which reaches your terminal and every seat.

| Variable | What it changes |
|---|---|
| `AGENT_TEAM_HUMAN` | Your name on the board and in questions. Your seat is the name in lowercase. Default: `user`. |
| `AGENT_TEAM_TRACKER` | Where the work comes from when your words name no link: `github` (issues, the default) or `linear` (through the Linear MCP server). A Linear or GitHub link in the start command always wins. See [trackers](plugins/rex-agent-team/docs/trackers.md). |
| `AGENT_TEAM_MAC_LINEUP` | The lineup `launch/mac` uses, if you keep your own outside the repo. |
| `AGENT_TEAM_SERVER_LINEUP` | The lineup the server scripts use. A lineup's `host_lineup` key gives its path on the server. |
| `TEAM_RUNS_ROOT` | Where run folders go on a Mac (default `~/.local/state/rex-agent-team/mac/runs`) and for issue lanes and alert triage (default `~/.local/state/rex-agent-team/lanes/runs`). |
| `AGENT_TEAM_STATE` | The Linux server's state folder; its runs go under `<state>/server/runs`. Default: `~/.local/state/rex-agent-team`. |
| `AGENT_TEAM_PG_PORT` | The port of the Linux server's Postgres cluster. Change `store` in the lineup to match. Default: `5433`. |
| `AGENT_TEAM_PYTHON` | The Python 3.14 or newer to try first. Default: the first one found. |
| `AGENT_TEAM_PSQL` | The `psql` to run, if Homebrew's `postgresql@18` is not linked onto your `PATH`. Default: `psql`. |
| `TEAM_SLACK_TOKEN`, `TEAM_SLACK_USER` | The [Slack bot](plugins/rex-agent-team/docs/slack.md)'s token and your member ID, for a team on this Mac whose record is in Postgres. Default: no bot. |
| `AGENT_TEAM_DIR`, `ISSUE_LANES_DIR` | Where each plugin finds the other, if neither the repo layout nor the plugin cache does. |

Cloud lanes have their own settings, in their own `.env`: [every lane setting](plugins/rex-agent-team/docker-sandbox-environments/docs/settings.md).

## Before you run it

- **The shipped rosters start every agent CLI with its permission prompts off** (`claude --dangerously-skip-permissions`, `codex --dangerously-bypass-approvals-and-sandbox`, `agy --dangerously-skip-permissions`, `cursor-agent --yolo`). Each seat's `command` in the roster is yours to change. Agents run as you, with your credentials, in the repo you point them at.
- **The board listens on the network.** On the Mac it binds to 127.0.0.1 unless the lineup's `board_bind` changes it. The Linux server and the issue lanes serve on the machine's Tailscale address. Anyone your tailnet lets reach that machine can read the board, and for issue lanes and alert triage kept on files, their whole run folder. Only devices of the tailnet user running the board can post comments. See [SECURITY.md](SECURITY.md).

## Repository layout

```
.claude-plugin/marketplace.json   the marketplace both plugins install from
plugins/rex-agent-team/               the team plugin: scripts, launchers, lineups, skills, cloud lanes, tests
plugins/rex-issue-lanes/              the issue-lanes plugin
docs/                             the architecture, in pictures, and how Rex differs from cmux
AGENTS.md                         the rules for coding agents working here (CLAUDE.md imports it)
```

## Contributing

Bug reports and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first. Report security problems privately as [SECURITY.md](SECURITY.md) describes, not in public issues.

## License

[MIT](LICENSE)
