#!/usr/bin/env python3
"""review: the one local review of a ticket's diff before its first push, by Sonnet with no tool
that starts other agents.

  review.py [--run RUN_DIR] [--seat SEAT] TICKET [--base REF] [--again WHY]

It diffs the ticket's worktree against the merge base with --base (default origin/main), records a
`local review` note on the board, and runs `claude -p --model sonnet --disallowedTools
Agent,Task,Workflow` on the diff; the review prints to stdout. A ticket gets one local review: a
rebase does not call for another. When the code changed after the review, or the repo's push hook refuses
the old review after a rebase or a squash-merged parent, --again WHY runs one more and records why. After
that, CI and the review bots on GitHub review each push.

When the run's team.toml sets `review_command` (a shell command, written by the orchestrator), or
`review_commands` for the seat's CLI (`claude`, `codex`, ...), that command runs in the ticket's worktree in place of `claude -p`: a repo's pre-push hook can then get
the receipt its own review command writes. It is sent no diff (stdin is empty; it reads its own) and
gets `TEAM_REVIEW_BASE` set to `--base` (default `origin/main`) in its environment so it can diff the
requested base. Its output goes to the seat, and the note and exit codes
below are the same.

The plugin's team hook refuses other headless agent CLIs in a team run; this script is the way
through for this one review. RUN_DIR defaults to env TEAM_RUN and SEAT to env TEAM_SEAT.
A review is recorded only when the reviewer exits 0, so a failed one can be run again.
Exit 0 reviewed, 1 refused (already reviewed), 2 bad input, else the reviewer's own exit code.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board

MODEL = "sonnet"
PROMPT = (
    "Review this diff before it is pushed. Report only real defects: bugs, regressions, missing "
    "negative cases, tests that prove nothing, unsafe actions. For each one give the file and "
    "line, what goes wrong and with which input, and name its defect class in a few words. Say "
    "plainly when you find nothing. Do not start other agents. The diff:\n\n"
)


def review_command(run: Path, seat: str) -> str | None:
    """The run's own review command for `seat`: its CLI's, else the one for every CLI."""
    settings = board.team_settings(run)
    per_cli = settings.get("review_commands")
    row = board.roster(run).get(seat, {})
    first = (str(row.get("command") or "").split() or [str(row.get("cli") or "")])[0]
    own = per_cli.get(Path(first).name) if isinstance(per_cli, dict) else None
    for command in (own, settings.get("review_command")):
        if isinstance(command, str) and command.strip():
            return command
    return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="review.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--run")
    p.add_argument("--seat")
    p.add_argument("ticket")
    p.add_argument("--base", default="origin/main")
    p.add_argument(
        "--again", metavar="WHY", help="the code changed since the last review, or the push hook refuses it after a rebase"
    )
    args = p.parse_args(argv)
    run_s = args.run or os.environ.get("TEAM_RUN")
    try:
        if not run_s:
            raise board.BoardError("which run? pass --run RUN_DIR or set TEAM_RUN")
        run = Path(run_s).expanduser().resolve()
        seat = board.seat_of(args, run)
        events, _ = board.read_events(run)
        t = board.ticket(board.fold(events), args.ticket)
        done = [e for e in events if e["id"] == t["id"] and e.get("review")]
        if done and not args.again:
            raise board.Refused(
                f"{t['id']} had its local review ({done[-1].get('ts')}); CI and the review bots "
                "take it from here. --again WHY only when the code changed since, or when the "
                "push hook refuses that review after a rebase or a squash-merged parent"
            )
        wt = board.workdir(t)
        if not wt:
            raise board.BoardError(f"{t['id']} has no worktree on this machine")
        diff = board.git(wt, "diff", "--merge-base", args.base)
        if diff is None:
            raise board.BoardError(f"git could not diff {wt} against {args.base}")
        if not diff.strip():
            raise board.BoardError(f"{t['id']} has no changes against {args.base}")
        why = board.one_line(args.again, "why") if args.again else None
        command = review_command(run, seat)
        by = "the run's review_command" if command else MODEL
        text = f"local review by {by}" + (f", again: {why}" if why else "")
    except board.Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    except board.BoardError as e:
        print(f"review: {e}", file=sys.stderr)
        return 2
    # Without TEAM_TRANSPORT the reviewer's plugin hooks leave the seat's inbox alone; TEAM_RUN stays
    # for the team guard.
    env = {k: v for k, v in os.environ.items() if k != "TEAM_TRANSPORT"}
    try:
        if command:
            r = subprocess.run(
                command,
                shell=True,
                stdin=subprocess.DEVNULL,
                cwd=wt,
                env={**env, "TEAM_REVIEW_BASE": args.base},
                check=False,
            )
        else:
            r = subprocess.run(
                ["claude", "-p", "--model", MODEL, "--disallowedTools", "Agent,Task,Workflow"],
                input=PROMPT + diff,
                text=True,
                cwd=wt,
                env=env,
                check=False,
            )
    except OSError as e:
        print(f"review: the reviewer did not start ({e}); nothing recorded", file=sys.stderr)
        return 2
    if r.returncode != 0:
        print(
            f"review: the reviewer exited {r.returncode}; nothing recorded, so run it again",
            file=sys.stderr,
        )
        return r.returncode
    try:
        board.change(
            run, lambda _: [board.event(seat, "note", t["id"], text=text, review=True)]
        )
    except board.BoardError as e:
        print(f"review: reviewed, but the board did not record it: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
