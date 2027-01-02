# rex-issue-lanes

Carry a list of GitHub issues to ready-to-merge PRs in parallel, one issue per lane, on one Mac, each lane a window of one Rex session. An orchestrator builds the queue from what you name (an issue, a label, a master-list issue), hands each lane one issue, and grades the result. Each lane checks the bug still happens, plans, builds, opens the PR and carries it through review. Lanes never merge; you or the orchestrator do.

It runs on rex-agent-team's engine (the board, messages, logbook and report cards), so install both:

```
/plugin marketplace add ~/Projects/rex-agent-teams   # your clone of this repo
/plugin install rex-agent-team@rex-agent-teams
/plugin install rex-issue-lanes@rex-agent-teams
```

## Start the lanes

In any terminal on the Mac that will run the seats, from the root of your clone of the repo (`cd rex-agent-teams`), with [Rex](https://superlogical.com/rex) installed:

```
plugins/rex-agent-team/launch/lanes --dry-run --dir ~/Projects/my-repo   # each seat's command; starts nothing
plugins/rex-agent-team/launch/lanes --dir ~/Projects/my-repo
```

`--dir` defaults to the current directory. `/rex-issue-lanes:lanes` does the same from inside Claude Code. The launcher runs `scripts/lanes_up.py`, which finds rex-agent-team beside it in a clone or in the plugin cache (`lanes_up.py --agent-team` prints the folder; `AGENT_TEAM_DIR` overrides it).

To look at lanes that run on another machine, start them there first (Rex's server runs there, added here with `rex hosts`), then run `plugins/rex-agent-team/launch/lanes --view-from <host>`. The Rex app shows that host's `lanes` session by itself, so nothing is attached: the command reads the host's Rex server (`rex -S <host>`), lists which seats of the lineup run there and which don't, and opens the board page in this Mac's browser when the host serves it. It starts, types into and closes nothing. Seats are always started on their own machine, where they have its logins.

You get one Rex session, `lanes`, with a window per seat: `orchestrator`, `lane1` to `lane11`, `watch` (a Haiku seat that keeps an eye on the machine and the board) and `board`. Each window holds a shell that the launcher typed the seat's line into (`export TEAM_TRANSPORT=rex TEAM_SEAT=<seat> TEAM_RUN=<run folder>; <command>`; a `claude` command also gets `--plugin-dir` for rex-agent-team, so the inbox hooks that carry agent messages load, and, in bash and zsh, a shell function before it adds that flag to any `claude` typed without it, so a bare `claude --resume` in that window loads them too). The Rex server keeps the session, so the seats keep running when the app closes or restarts. Run the launcher again to reopen missing windows; it types nothing into a seat that is already running. Then, in the orchestrator window:

```
/rex-issue-lanes:start-team work the bugs label
```

or a master-list issue URL, or `pick up where we left off`. `/rex-issue-lanes:start-lanes` is the same command.

Requirements: macOS with [Rex](https://superlogical.com/rex) (its `rex` command on your PATH), Postgres (unless you take `store` out of the lineup to keep the record in files), `python3` 3.14 or newer, `gh` logged in, and the CLIs in `lineups/lanes-roster.json` (`claude`, `codex`, `agy`, `cursor-agent`, `pi`). The roster starts the CLIs with their permission prompts off (`claude --dangerously-skip-permissions`, `codex --dangerously-bypass-approvals-and-sandbox`, `agy --dangerously-skip-permissions`, `cursor-agent --yolo`). Each seat's `command` is yours to edit, and the lanes run with your own credentials in the repo you give them. Changing models and restarting seats work as in [rex-agent-team's README](../rex-agent-team/README.md#lineups-and-rosters).

## Runs and the board

Runs live under `$TEAM_RUNS_ROOT`, else `~/.local/state/rex-agent-team/lanes/runs`. The record is in Postgres, in the same database as the Mac team's (the lineup's `store`); make it once per Mac with `plugins/rex-agent-team/launch/mac --setup-db`. A lane asks you a question by blocking its ticket with `--human`. The `board` window runs `board.py show` every 15 seconds, and serves the live board, where you can comment on any ticket, at `http://<this Mac's tailnet name>:8899/` for any device on your tailnet, or at `http://127.0.0.1:8899/` without Tailscale. The launcher opens that page once in this Mac's browser when it answers (Rex's Remote Control setting must allow `rex open`; the URL is printed either way). Take `store` out of the lineup to keep the record in the run folder's files instead, with no comments. Switch either way with `--fresh`: it kills the lanes session, then starts every seat on the new run. Without it, a switch to Postgres is refused when the run it would take up keeps its record in files, as is a start on a new Postgres run while seats run on another, and a switch to files leaves the seats still running on the Postgres run while the ones it starts go on the new one.

| Option | What it does |
|---|---|
| `--fresh` | kills the lanes session, which ends every seat (it refuses when your own shell is a seat), then starts the lineup in a new run folder (the old one is kept) |
| `--roster` | starts nothing; rewrites the roster from the seats that are running, for seats you restarted by hand |
| `--run`, `--runs-root`, `--lineup` | override the defaults |
| `--workspace` | the title the roster records for these lanes (the Rex session is always `lanes`, with the lineup's `sessions` prefix in front) |

## QA after release

A merge does not ship: the orchestrator gathers merged PRs into a release (rex-agent-team's `orchestrator-loop` skill). After a release, a MEDIUM-or-higher lane other than the builder checks the changes on the running app, once per release. The build ticket and build tracker issue close at merge, while the release QA ticket stays open until QA passes; any QA failure or release follow-up opens a new tracker issue, as described in [rex-agent-team's QA section](../rex-agent-team/README.md#qa-on-released-work). For an existing run without the `qa` class, first copy the template's `[steps.qa]` block into its `team.toml`.

## Files

| Path | What it is |
|---|---|
| `lineups/lanes.json`, `lineups/lanes-roster.json` | the lanes' lineup and models |
| `scripts/lanes_up.py` | starts the seats (also used by agent-team's `launch/alert-triage`) |
| `scripts/pr_round.py` | compact PR review rounds |
| `../rex-agent-team/bin/board`, `../rex-agent-team/bin/team` | the board and messages, shared with rex-agent-team; its README lists the commands |
| `skills/run-lanes` | how the orchestrator runs the lanes: queue, seats by rung, the defect-class stop, memory limits on a 16 GB Mac, grading |
| `templates/lanes/brief.md` | what each lane reads before every issue |

## pr_round.py

A lane spends its calls on fixes, so its review rounds go through one small tool that shells out to `gh`. Every command takes `--repo OWNER/REPO` (default: the current repo). Exit codes: 0 ok, 1 a GitHub call failed, 2 bad input.

- `pr_round.py threads 12` lists unresolved review threads one per line (`--all` for every thread, `--out FILE` or `--json` for the full JSON).
- `pr_round.py apply 12 plan.json` posts replies and resolves threads from a plan of `{"thread_id", "root_comment_id", "body" or "body_file", "resolve"}` entries. The plan is checked against the PR's real threads before any write, `body_file` must stay inside the plan's folder, threads already resolved are skipped, and it refuses to run while you have a pending review. `--dry-run` makes no calls.
- `pr_round.py status 12` is the PR in at most eight lines: state, merge state, review decision, head, unresolved threads, check counts, and the failing and pending checks.

## Tests

```
uv run --with pytest pytest -q tests
```

Run it in this folder. The tests run against fake `gh`, `rex`, `ssh` and `tailscale` commands; nothing reaches GitHub or a real Rex server.
