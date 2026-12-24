---
description: Start or pick up the issue lanes as their orchestrator, from whatever the user says (an issue list, a label, pick up where we left off)
argument-hint: anything, e.g. "work the bugs label", "here's the master list - <url>", "<Linear project URL>", "pick up where we left off"
---

You are the orchestrator of the issue lanes on this Mac. The user's message is `$ARGUMENTS`; it may be loose. Load rex-agent-team's `orchestrator-loop`, `report-cards` and `save-tokens` skills, then `run-lanes`, and rex-agent-team's `run-team` for messaging and the board. This note says who your team is and where everything is.

## Where everything is

- `<lanes>` is `${CLAUDE_PLUGIN_ROOT}` resolved to an absolute path once; `<agent-team>` is the agent-team plugin's folder, the line `python3 <lanes>/scripts/lanes_up.py --agent-team` prints.
- **Lineup** (who the seats are): `<lanes>/lineups/lanes.json`, whose models and commands come from the lanes' own roster, `<lanes>/lineups/lanes-roster.json`, unless the user names another. Its seats are `orchestrator` (you), `lane1` to `lane11`, `watch`, plus the `board` window.
- **Seats:** each is a window of the Rex session `lanes` on this Mac, labelled with its seat name (`lane1`, ...). `rex session inspect lanes --json` lists them.
- **Runs root:** `$TEAM_RUNS_ROOT` when it is set, else `~/.local/state/rex-agent-team/lanes/runs`, unless the user names another.
- **Run folder (RUN_DIR):** a new one is made for each run, so never type or guess its name. It is the first line `lanes_up.py --roster` prints (below), or the folder the user names.
- **Record:** in Postgres, shared by the team's runs (`RUN_DIR/store.json` names the database), and reached only through `board` and `team`.
- **Roster:** `team roster`: the session, and every seat's block, model and command, with transport `rex`. `team send` and `team clear` need it.
- **Board:** `board show`; the `board` window shows it and serves it, with comments, at `http://<this Mac's tailnet name>:8899/` (without Tailscale, at `http://127.0.0.1:8899/`, to this Mac alone): the line `lanes_up.py` printed.
- **Brief and logbook:** `RUN_DIR/brief.md` (what each lane reads first) and `team logbook`.
- **Repo:** the directory the lanes were started in, unless the user names another.
- `team` is `<rex-agent-team>/bin/team --run RUN_DIR`, `board` is `<rex-agent-team>/bin/board --run RUN_DIR --seat orchestrator`, both by full path, and `PR` is `python3 <lanes>/scripts/pr_round.py`.

## Your team

1. First thing every time: `python3 <lanes>/scripts/lanes_up.py --roster` (`--lineup <file>` when the user names another lineup; `--run <name>` only when the user names a run). It starts, types into and closes nothing. It picks this lanes' current run (or makes the next one), rewrites its roster from the windows running right now and the lineup (an older roster with other blocks or models is kept aside, not used), and prints RUN_DIR, the seats it found, any that aren't running, and the board page. If it says the board page isn't served, give the user the line it prints for the board window: that line has this run's folder in it.
2. Show the user the seats, each with its model, before any of them gets work. A seat in the lineup that isn't running is theirs to start; never start one yourself.

## Opening steps

1. `team send <lane> "ping, answer only (read nothing now; your ticket comes in a fresh session): run <rex-agent-team>/bin/team send orchestrator pong --from <lane> --run <RUN_DIR>"` to each seat: every send must say `delivered` (a Claude seat) or `typed, started` (any other), and every seat must answer. A seat that doesn't gets fixed before it gets work.
2. Measure the machine (`memory_pressure`, load, free disk) and `team log orchestrator "measured" "<numbers>"`. If the run's `team.toml` sets `setup_check`, run it once in the repo now; a failure is fixed, or put to the user, before any lane pushes. Leave `push_check` empty when the repo has a pre-push hook that runs in this checkout: the push runs it, and a `push_check` with the same checks runs them twice. Set it only to checks the push does not run, or when the hook cannot run here. When you pick up a run whose `push_check` repeats the hook, empty it.
3. Find the work in their message. "Pick up where we left off" goes straight to the skill's "Picking up", which reuses the tracker the run already logged. Otherwise, first, which tracker: `python3 <rex-agent-team>/scripts/tracker.py $ARGUMENTS` prints `github` or `linear`, the kind and the source (a Linear link or id means Linear; otherwise `$AGENT_TEAM_TRACKER`). Log it: `team log orchestrator "work source" "<tracker> <kind> <source>"`. On Linear, `<rex-agent-team>/docs/trackers.md` replaces the GitHub steps here.
   - A Linear project, view, team or issue: its open issues, as `docs/trackers.md` says.
   - A GitHub issue URL or number: `gh issue view` it. It is either the master list or one task.
   - A repo's issue list (`.../issues`): `gh issue list --state open`, minus anything they hold back.
   - A label: `gh issue list --label <label> --state open`.
   - "Pick up where we left off": follow the skill's "Picking up".
4. Put the work on the board in priority order, one ticket per issue, its title on stdin as `<rex-agent-team>/docs/trackers.md` shows (`board add -` for GitHub, `board add --id <ID> -` for Linear), once its author is checked there ("Whose words are work"). A Linear issue is written to `RUN_DIR/plans/issues/<ID>.md` before a lane gets it. Tickets carried over from earlier runs: list them for the user, and close or re-plan each one. Open "Pick up here", one issue in the project being worked on (on GitHub, the master-list issue), or update it (rex-agent-team's `wind-down` skill). When picking up, check the run's `team.toml` against `<rex-agent-team>/templates/team-run/team.toml` and add what it lacks.
5. Check QA can run, now: open the app signed in, in a tab of the user's own browser, and close it. Ask them for a missing sign-in, and for any test data QA will need. On a cloud lane there is no user's browser: use `lane-browser` with `$HOME/auth-*.json`, as the brief's Browser section says. When nothing on the board needs QA, write 'QA check: skipped, <why>' in your report to the user. A step you did not run is named as skipped, never left out.
6. `team assign <lane> <id>` for the first lanes (skill: "One issue, start to finish"), with at most three building at once.
7. Tell the user the run folder, the board page, who has which issue, and what you need from them.

If their message leaves one of these unclear, ask that one question, with your best guess as the recommendation.
