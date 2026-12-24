# Team run {{run}}

Working files of one multi-agent run, started by a machine's launcher or the agent-team plugin's `/rex-agent-team:orchestra` or `/rex-agent-team:start-team` command.

The run's record (the roster, the board, comments, the logbook, the ledger, messages) is its store, reached only through `{{board}}` and `{{team}}` (`board` and `team` below). With a `store.json` in this folder, the store is the team's Postgres database, shared by all of its runs, and the board is served live from it. Without one, the store is this folder's own files.

| File | What |
|---|---|
| `store.json` | the database, team and run id, when the record is in Postgres |
| `lineup.json` | the lineup `orchestra.py up` started (when it did) |
| `team.toml` | which seats fill which step classes; who merges |
| `brief.md` | the lane rules every seat reads before a task |
| `plans/` | each seat's plan and diff summary, and the ruling on it |
| `report-cards.md` | the rubric for the board's report cards |
| `msgs/` | long messages in full |

A run on files also has:

| File | What |
|---|---|
| `agents.json` | the team: seat, role, harness, model, and its Rex block (the session is at the top) |
| `tickets.jsonl` | the board's record: every take, note, put, drop, block, done, round, handoff, outcome, regression and grade, appended by `board`; on a lane, and wherever the team keeps a Postgres store, the record is in Postgres and this file is absent: read it with `board show` |
| `board.md`, `board.html` | the board and the report cards, rebuilt from `tickets.jsonl` on every change |
| `logbook.md` | one row per step, appended with `team log` |
| `ledger.jsonl` | one row per assignment in a pipeline round; `team tally` reads it |
| `messages.jsonl` | every message sent |
