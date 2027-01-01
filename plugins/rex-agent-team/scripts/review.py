#!/usr/bin/env python3
"""review: the one local review of a ticket's diff before its first push, by Sonnet with no tool
that starts other agents, runs shell commands or edits files.

  review.py [--run RUN_DIR] [--seat SEAT] TICKET [--base REF] [--again WHY]

It diffs the ticket's worktree against the merge base with --base (default origin/HEAD, else origin/main), records a
`local review` note on the board, and runs `claude -p --model sonnet --disallowedTools
Agent,Task,Workflow,Bash,Edit,Write,NotebookEdit` on the diff; the review prints to stdout. A ticket gets one local review per attempt (reopening or clearing a lost worktree resets the gate): a
rebase does not call for another. When the code changed after the review, or the repo's push hook refuses
the old review after a rebase or a squash-merged parent, --again WHY runs one more and records why. After
that, CI and the review bots on GitHub review each push.

When the run's team.toml sets `review_command` (a shell command, written by the orchestrator), or
`review_commands` for the seat's CLI (`claude`, `codex`, ...), that command runs in the ticket's worktree in place of `claude -p`: a repo's pre-push hook can then get
the receipt its own review command writes. It is sent no diff (stdin is empty; it reads its own) and
gets `TEAM_REVIEW_BASE` set to `--base` (default `origin/HEAD`, else `origin/main`) and `TEAM_CLI` set to the program
the seat's command in the roster runs, such as `claude` or `codex`, in its environment, so it can diff
the requested base and route by CLI instead of seat name. When the primary reviewer fails with a provider rate limit (HTTP 429, `rate_limit`,
`RESOURCE_EXHAUSTED`, `hit your limit`) and `review_fallback` is set in `team.toml` to a different
command, `review.py` prints the primary output and runs `review_fallback` automatically with the same
environment. Its output goes to the seat, and the note and exit codes
below are the same.

The plugin's team hook refuses other headless agent CLIs in a team run; this script is the way
through for this one review. RUN_DIR defaults to env TEAM_RUN and SEAT to env TEAM_SEAT.
A review is recorded only when the reviewer exits 0, so a failed one can be run again.
Exit 0 reviewed, 1 refused (already reviewed), 2 bad input, else the reviewer's own exit code.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import IO, Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import minder
import secrets_hidden
import team

MODEL = "sonnet"
# 2026-12-30: 14-round local-review spiral on a 40-line spec (+327 lines) before Stop 2
LOCAL_REVIEW_ALERT = 3
# A provider's limit as a CLI prints it: the error starts the line. A finding that speaks of one is no such line.
RATE_LIMIT = re.compile(
    r"\W*(?:(?:API )?error(?: \(attempt \d+\))?: .*(?:\b429\b|rate.limit|RESOURCE_EXHAUSTED|hit your .*limit)|(?:Error|HTTP) 429\b|rate_limit_error|RESOURCE_EXHAUSTED|You.ve hit your .*limit)",
    re.IGNORECASE,
)
# Without Bash the reviewer still has Read, Grep and Glob. An edit it made would be in the push but not in the diff it read.
READ_ONLY = "Agent,Task,Workflow,Bash,Edit,Write,NotebookEdit"
PROMPT = (
    "Review this diff before it is pushed. Inspect the diff and repo files read-only; do not run "
    "tests or shell commands. Report only real defects: bugs, regressions, missing "
    "negative cases, tests that prove nothing, unsafe actions. For each one give the file and "
    "line, what goes wrong and with which input, and name its defect class in a few words. Say "
    "plainly when you find nothing. Do not start other agents. The diff:\n\n"
)


def review_command(run: Path, cli: str) -> str | None:
    """The run's own review command: the one for `cli`, else the one for every CLI."""
    settings = board.team_settings(run)
    per_cli = settings.get("review_commands")
    own = per_cli.get(cli) if isinstance(per_cli, dict) else None
    for command in (own, settings.get("review_command")):
        if isinstance(command, str) and command.strip():
            return command
    return None


def review_fallback(run: Path) -> str | None:
    """Optional fallback review command from team.toml when the primary reviewer hits a rate limit."""
    command = board.team_settings(run).get("review_fallback")
    return command if isinstance(command, str) and command.strip() else None


def run_reviewer(command: str | list[str], given: str | None, wt: str | Path, env: dict[str, str], watch: bool) -> tuple[int, bool]:
    """Run a reviewer in `wt` on the text `given`; what it writes reaches the seat as it comes. Its exit code and,
    with `watch`, whether a line of it names a provider's rate limit."""
    pipes: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True, "errors": "replace"} if watch else {}
    limits: list[str] = []

    def pass_on(lines: IO[str], to: IO[str]) -> None:
        for line in lines:
            to.write(line)
            to.flush()
            if RATE_LIMIT.match(line):
                limits.append(line)

    with tempfile.TemporaryFile("w+") as f:
        f.write(given or "")
        f.seek(0)
        stdin = subprocess.DEVNULL if given is None else f
        with subprocess.Popen(command, shell=isinstance(command, str), stdin=stdin, cwd=wt, env=env, **pipes) as p:
            if watch:
                readers = [threading.Thread(target=pass_on, args=a) for a in ((p.stdout, sys.stdout), (p.stderr, sys.stderr))]
                for reader in readers:
                    reader.start()
                for reader in readers:
                    reader.join()
            return p.wait(), bool(limits)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="review.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--run")
    p.add_argument("--seat")
    p.add_argument("ticket")
    p.add_argument("--base")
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
        done: list[dict[str, object]] = []
        for e in events:
            if e["id"] != t["id"]:
                continue
            if e["op"] == "reopen" or e.get("worktree_gone"):
                done.clear()
            elif e.get("review"):
                done.append(e)
        if done and not args.again:
            raise board.Refused(
                f"{t['id']} had its local review ({done[-1].get('ts')}); CI and the review bots "
                "take it from here. --again WHY only when the code changed since, or when the "
                "push hook refuses that review after a rebase or a squash-merged parent"
            )
        wt = board.workdir(t)
        if not wt:
            raise board.BoardError(f"{t['id']} has no worktree on this machine")
        base = args.base or board.default_base(wt)
        diff = board.git(wt, "diff", "--merge-base", base)
        if diff is None:
            raise board.BoardError(f"git could not diff {wt} against {base}")
        if not diff.strip():
            raise board.BoardError(f"{t['id']} has no changes against {base}")
        why = board.one_line(args.again, "why") if args.again else None
        cli = team.harness_of(board.roster(run).get(seat, {}))
        command = review_command(run, cli)
        fallback = review_fallback(run)
        if fallback and command and fallback.strip() == command.strip():
            fallback = None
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
    env_command = {**env, "TEAM_REVIEW_BASE": base, "TEAM_CLI": cli}
    try:
        if command:
            code, limited = run_reviewer(command, None, wt, env_command, bool(fallback))
        else:
            claude = ["claude", "-p", "--model", MODEL, "--disallowedTools", READ_ONLY]
            code, limited = run_reviewer(claude, PROMPT + diff, wt, env, bool(fallback))
        if code != 0 and fallback and limited:
            print("review: primary reviewer hit a rate limit; running review_fallback", file=sys.stderr, flush=True)
            code, _ = run_reviewer(fallback, None, wt, env_command, False)
            text = "local review by the run's review_fallback (primary rate-limited)" + (f", again: {why}" if why else "")
    except OSError as e:
        print(f"review: the reviewer did not start ({e}); nothing recorded", file=sys.stderr)
        return 2
    if code != 0:
        print(
            f"review: the reviewer exited {code}; nothing recorded, so run it again",
            file=sys.stderr,
        )
        return code
    try:
        board.change(
            run, lambda _: [board.event(seat, "note", t["id"], text=text, review=True)]
        )
    except board.BoardError as e:
        print(f"review: reviewed, but the board did not record it: {e}", file=sys.stderr)
        return 2
    rounds = len(done) + 1
    if rounds >= LOCAL_REVIEW_ALERT:
        print(
            secrets_hidden.hide(
                f"review: {t['id']} has {rounds} local reviews on this attempt — record valid findings with "
                f"`board finding {t['id']}` and stop for a redesign on any repeating class"
            ),
            file=sys.stderr,
        )
        if rounds % LOCAL_REVIEW_ALERT == 0:
            lead = minder.lead(run)
            if seat != lead:
                detail = f" (latest: {why})" if why else ""
                minder.send(
                    run,
                    lead,
                    secrets_hidden.hide(
                        f"{t['id']} ({seat}) has {rounds} local reviews on this attempt{detail}: "
                        "inspect the diff and check whether findings repeat a defect class"
                    ),
                    "review",
                    when_idle=True,
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
