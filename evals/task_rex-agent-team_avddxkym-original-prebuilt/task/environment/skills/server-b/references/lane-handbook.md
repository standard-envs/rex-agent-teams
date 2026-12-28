# Lane handbook

Read this before your first task. Each line here was a failed call in an earlier run.

## Shell

- The Bash tool on the server runs zsh. A variable holding a command is not word-split: write the
  command out, or use an array. A glob that matches nothing is an error: quote it or check first.
- Don't name a shell helper after an existing alias (`g`, `gs`, `ll`, ...).
- Quote every argument that holds spaces, `#`, `*`, `?` or brackets.

## The team commands

- `board` and `team` are the absolute paths the brief gives you. Don't search for them; there may be
  more than one copy on the machine, and only the brief's is current.
- Pass the run as the full path (`--run <run folder>`), or rely on `TEAM_RUN` in a launcher seat.

- Board notes are capped at 300 characters. Longer text goes in a file under the run's `plans/`,
  and the note names the file.
- `board --help` and `board <command> --help` list exact arguments; read them before guessing.
- `board take <id>` before you touch a ticket, every time, including after a restart. Never work a ticket
  you do not hold.

## Git

- Check the default branch before branching: `git remote show origin | sed -n 's/.*HEAD branch: //p'`.
  Not every repo uses `main`.
- Worktrees go under the repo's `.worktrees/`.
- Never write in another seat's worktree or folder.

## Database

- The database CLI runs one statement per call.

## Reports

Message the orchestrator at four moments, one line each, in single quotes:

- plan ready: `plan ready <ticket> <plans/ file>`
- blocked: `blocked <ticket>: <what you need>`
- PR open: `PR open <ticket> <URL>`
- done: `done <ticket>`

## After a compaction

Re-read the brief's "This run's rulings" section and your ticket's notes before the next step.
