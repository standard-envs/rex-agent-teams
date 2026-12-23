# Rex vs cmux: what changed in the port

`rex-agent-teams` is `agent-teams` with its terminal layer moved from cmux and tmux to [Rex](https://superlogical.com/rex). The plugins are renamed (`rex-agent-team`, `rex-issue-lanes`) and keep their own state, so both repos install and run side by side. Apart from what is below, everything is the same as in `agent-teams`: the commands, lineups, the board, the logbook, report cards, the Postgres store and the skills.

## Running both side by side

| | agent-teams | rex-agent-teams |
|---|---|---|
| Plugins | `agent-team`, `issue-lanes` | `rex-agent-team`, `rex-issue-lanes` (marketplace `rex-agent-teams`) |
| State | `~/.local/state/agent-team` | `~/.local/state/rex-agent-team` |
| Database | `agent_team` | `rex_agent_team` |
| Board ports | Mac and server 8797, server-b 8796, alert triage 8798, lanes 8799 | 8897, 8896, 8898, 8899 |

The hooks of `rex-agent-team` do nothing unless a session was started with `TEAM_TRANSPORT=rex`, so having both plugins installed changes nothing for cmux seats.

## The terminal layer

| agent-teams | rex-agent-teams |
|---|---|
| cmux workspace `Mac Orchestra`, a tab per seat | Rex session `Mac Orchestra`, a window (tab) per seat |
| surface ref (`surface:12`), changes when cmux restarts | block id (`block:<uuid>`), never reused; the roster keeps it |
| `cmux send --paste`, `cmux send-key enter` | `rex send -- TEXT`, `rex send-key enter` |
| `cmux read-screen` | `rex capture --trim` |
| busy/idle read from the screen | Claude seats: the program status Claude reports to Rex (working, idle, blocked); others: the screen |
| board in a cmux browser tab | a `board` terminal tab running `board.py show`, and `rex open URL` for the page (needs the Rex app's Remote Control) |
| issue lanes: a `cmux local-tmux` session per lane, each in its own tab | the lanes are windows of one Rex session, `<prefix>lanes`; Rex sessions outlive the app |
| `--ssh HOST`: a `cmux ssh` workspace | `rex -S HOST`: the session lives on HOST's Rex server, and every call goes there |
| Linux server: tmux sessions, viewed with Ptyxis, cmux-tui or `ssh -tt tmux attach` tabs | one Rex session on the server's Rex server, shown in the Mac's Rex app (`rex hosts add`); the attach scripts are retired |

## The browser

cmux has a browser of its own. Rex has none, so a rule in `agent-teams` about cmux's browser is not copied here as it is:

| Where the seats run | What they use |
|---|---|
| Mac | the user's own browser, in a tab the seat opens and closes (the `live-qa` skill) |
| Linux server | none: QA that needs one goes to a Mac seat |
| Cloud lane | `lane-browser`, a headless one with nothing signed in ([sandbox.md](../plugins/rex-agent-team/docker-sandbox-environments/sandbox.md)) |

## Hooks

In `agent-teams` a Grok (`cursor-agent`) seat gets the team's hooks by loading the Claude Code plugin. A cloud lane turns that off in Grok's own settings and installs no plugin, so here the launcher writes `.grok/hooks/agent-team.json` in the folder the seats start in, kept out of git. Codex, Antigravity and Pi get theirs on their command line, as in `agent-teams`.

## Agent messages

cmux carries agent messages itself: `cmux agent message`, delivered by the hooks of cmux's `claude` wrapper. Rex has no such thing, so `rex-agent-team` brings its own:

- A message is a JSON file in `RUN_DIR/inbox/<seat>/` (`scripts/inbox.py`), with the same states as cmux: queued, delivered, read, failed. `team send`, `team inbox` and their output read the same as before.
- The plugin's hooks (`hooks/hooks.json`) do what cmux's wrapper did:
  - at session start, they tell the seat what it is, where its brief is, and that the orchestrator's messages are its assignments;
  - an async Stop hook waits for a message and wakes an idle seat (exit 2, shown as Stop hook feedback);
  - a PreToolUse/UserPromptSubmit hook hands a busy seat its messages at its next step.
- Every launch line is `export TEAM_TRANSPORT=rex TEAM_SEAT=<tab> TEAM_RUN=<run>; claude --plugin-dir <plugin> ...`, with a `claude` shell function (bash and zsh) before the command so a bare resume keeps the plugin.

Differences you will notice:

- A busy Codex seat gets an inbox message, as cmux queued one for the end of Codex's turn: its hooks hand it over with its next tool result, or before its turn ends. So does a busy agy, Grok, Cursor or Pi seat.
- `--reply-to` is gone; seats reply with `team send orchestrator "..." --from <seat>`.
- The inbox is plain files, so `ls RUN_DIR/inbox/<seat>/` shows every message.

## Checked live on this Mac

- A three-seat Haiku team started with `orchestra.py up`.
- `team status` read the seats as `blocked` on Claude's folder-trust prompt, then `idle`.
- Each seat received `ping: reply pong` and replied, and each reply woke the orchestrator.
- Killing the session left no inbox waiters running.

## Not yet checked on real machines

- The Linux server on a real box: `rex server install`, the exited-seat check, and `rex` on a non-interactive ssh PATH.
- Showing a remote session in the Mac app (`session.select`) and `rex open`, both of which need the app's Remote Control.
- Issue lanes and alert triage started for real.
- The team's hooks in real Grok, Antigravity and Pi seats.
