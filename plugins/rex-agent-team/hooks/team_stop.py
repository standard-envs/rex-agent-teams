#!/usr/bin/env python3
"""team_stop: the agent-team plugin's hook for a seat about to end its turn.

It starts the second AI on what the seat just did (scripts/checker.py), which the seat does not wait
for. A seat on any CLI but Claude Code is kept going to read the messages queued in its inbox, the
orchestrator too. And it keeps the seat going, once a turn, while its open PR needs work, a server it started for
a ticket in review still runs, or it has not answered a mistake. Open review threads alone or a
base conflict alone are said once per state. A held seat may always stop. A PR's needs, and a server in the ticket's folder,
wait while a `board bg` or `board ran --bg` the seat started for its ticket still runs.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import calls
import board
import holds
import pg
import team
import wake
from team_after import check, messages, other_cli

# seconds the PR reads may take: a gh read waits up to 60, and every CLI gives this hook 30 in all
LIMIT = 20


class Late(Exception):
    """GitHub was too slow to answer inside the hook's time."""


def late(*_: object) -> None:
    raise Late


# A seat was held 8 times on a mistake whose answer waited on its own real run (2026-12-13).
FRESH = timedelta(minutes=10)


def when(ts: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(ts))
    except ValueError:
        return None


def running(run: Path, mine: set[str]) -> bool:
    """Whether a `board ran --bg` or `board bg` on one of `mine` still runs: a process still writes its log.
    A job that ended with no `ran` recorded (refused, killed) holds nothing back."""
    jobs = None
    for log in (run / "ran").glob("*.log"):
        tid = log.stem.rpartition("-")[0]  # <id>-<stamp> (board ran --bg) or <id>-bg-<stamp> (board bg)
        if tid in mine or tid.removesuffix("-bg") in mine:
            jobs = jobs if jobs is not None else processes()
            if str(log) in jobs:
                return True
    return False


def processes() -> str:
    """Every running process's command line."""
    try:
        return subprocess.run(["ps", "-axww", "-o", "args="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def unfinished(run: Path, seat: str) -> str | None:
    """What `seat` still has to do before it stops; None when it may."""
    events = board.read_events(run)[0]
    if seat in board.holds_now(run, events):
        return None
    tickets = board.fold(events)
    told = {
        (e.get("run_id"), e.get("n")): when(e.get("ts"))
        for e in events
        if e["op"] == "told" and e["for_seat"] == seat
    }
    waiting = running(run, {t["id"] for t in tickets.values() if (t["seat"] or t["owner"]) == seat})

    def fresh(m: dict) -> bool:
        at = told.get((m.get("run_id"), m["n"]))
        return bool(at and datetime.now(UTC) - at < FRESH)

    todo = [
        f'mistake {m["n"]} has no answer ({m["what"]} {m["fix"]} Then `board answer {m["n"]} "<what you did>"`;'
        " an answer of what you are waiting on is enough for now)"
        for m in board.mistakes(run, events)
        if m["for_seat"] == seat and m["told"] and not m["answer"] and not (waiting and fresh(m))
    ]
    said: dict[Path, str] = {}  # written once nothing can time out any more: a reminder not given is given again
    for t in tickets.values():
        if (t["seat"] or t["owner"]) != seat or t["state"] not in ("taken", "review"):
            continue
        needs = board.pr_checked(run, t) if t["pr"] and board.unmerged(t) else None
        last = run / "locks" / f"threads-{team.safe_name(seat)}-{team.safe_name(t['id'])}-{t['pr']}"  # two repos can share a PR number
        mine = [e for e in events if str(e["id"]) == t["id"]]
        # the orchestrator's last word on it, by place: two of its events can be equal to the second
        at = next((i for i in range(len(mine) - 1, -1, -1) if mine[i].get("by") == "orchestrator" and mine[i]["op"] != "assign"), None)
        lead = mine[at]["op"] if at is not None else None
        # held, until the orchestrator's next word, or the ticket moving on (as board's hold ends)
        moved = at is not None and any(e["op"] in ("put", "drop", "reopen", "reassign") for e in mine[at + 1:])
        if needs and lead == "block" and t["state"] == "taken" and not moved:
            needs = None
        elif needs and lead == "ruling":  # leave its threads; a redesign is still the seat's
            needs = ", ".join(n for n in needs.split(", ") if "open review thread" not in n)
        once_only = bool(needs and (re.fullmatch(r"\d+ open review threads?", needs) or needs == "a conflict with its base"))
        key = f"{t['state']}:{needs}"
        if once_only and last.is_file() and last.read_text() == key:
            needs = None  # it was told, and waits for the round or its rebase/test run (2026-12-22, 2026-12-25)
        else:
            last.unlink(missing_ok=True)
        if needs and not running(run, {t["id"]}):  # the seat's own job on it may be what fixes it
            todo.append(f"PR {t['pr']} ({t['id']}) has {needs}")
            if once_only:
                said[last] = key
        where_ = board.run_dir(t) if t["state"] == "review" else None  # where `board bg` started it
        up = holds.left_running(where_, seat, run) if where_ else []
        if up and not running(run, {t["id"]}):  # its own `board bg` job may be what uses it
            todo.append(f"still running in {where_}: {', '.join(up)}")
    for path, needs in said.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text(needs)
    return "; ".join(todo) or None


def main() -> int:
    call = calls.read()
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if call is None or not run or not seat:
        return 0
    os.environ.setdefault("BOARD_LOCK_WAIT", "10")  # inside the hook's own time limit
    check(Path(run), seat, call)
    try:  # Grok's Stop call does not say it is Grok's: its roster row does
        takes = other_cli(call) or team.harness_of(board.roster(Path(run)).get(seat) or {}) in team.TAKES
    except (board.BoardError, pg.PgError, OSError, ValueError):
        takes = False
    said = messages(Path(run), seat) if takes else ""
    todo = None
    if not call.again and seat != "orchestrator":  # checked beside the messages: the next stop is `again`
        signal.signal(signal.SIGALRM, late)
        signal.setitimer(signal.ITIMER_REAL, LIMIT)
        try:
            todo = unfinished(Path(run), seat)
        except (board.BoardError, pg.PgError, OSError, ValueError, Late):  # the board or GitHub cannot be read
            todo = None
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    told = [said] if said else []
    if todo:
        told.append(keep_going_text(todo))
    wake.nudge(Path(run), "minder", b"t")  # the minder sends what waits for this seat's turn to end
    return calls.keep_going(call, "\n\n".join(told)) if told else 0


THREADS = re.compile(r"PR (\d+) \(\S+\) has (\d+ open review threads?)")


def keep_going_text(todo: str) -> str:
    """What the seat is told: open threads alone wait for the orchestrator's round; anything else is now."""
    threads = [THREADS.fullmatch(item) for item in todo.split("; ")]
    if all(threads):
        said = " ".join(f"PR {m[1]} has {m[2]}." for m in threads if m)
        return (
            f"{said} Answer them when the orchestrator sends the round (builder/review-findings step 1); "
            "if it has sent it, do it now."
        )
    hint = (
        " Run slow tests or pushes via `board bg <id> -- <command>`: this reminder waits while one runs."
        if any(item.startswith("PR ") for item in todo.split("; "))
        else ""
    )
    return f"Not finished: {todo}. Do it now. If you are waiting for an answer, say whose, and stop.{hint}"


if __name__ == "__main__":
    sys.exit(main())
