"""holds: the rules a seat is held by until it fixes what it broke.

A hold is an event in the run's record, and so is the release that ends it. `skills` and `stop` hold
everything a seat could ship: the plugin's hook (hooks/team_guard.py) refuses its edits, commits,
pushes and PRs. The others refuse one board command until it would pass. A held seat can always read,
send messages and use the board.
"""

from __future__ import annotations

import filecmp
import os
import re
import subprocess
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pg
import roles
import team
from shell_commands import simple_commands

READERS = {"cat", "bat", "nl", "less", "more", "sed"}  # commands that print a file
# each command of a shell line, with the folder it runs in
Located = Callable[[str, str], Iterable[tuple[list[str], Path]]]
# rule -> what the board says of a seat it holds
RULES = {
    "skills": "has not read its skills",
    "stop": "stopped",
    "own-pr": "its own PR needs work",
    "no-run": "no real run recorded",
    "running": "left a server running",
}


def open_holds(events: Iterable[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """seat -> rule -> the hold event, for every hold in one run's events that no release ended."""
    held: dict[str, dict[str, dict[str, Any]]] = {}
    for e in events:
        rules = held.setdefault(str(e.get("for_seat")), {})
        if e["op"] == "hold" and isinstance(e.get("rule"), str) and e["rule"] in RULES:
            rules[str(e["rule"])] = e
        elif e["op"] == "release" and e.get("rule"):
            rules.pop(str(e["rule"]), None)
        elif e["op"] == "release":  # a person's or the orchestrator's: every hold
            rules.clear()
    return {seat: rules for seat, rules in held.items() if rules}


def unread(
    events: Iterable[dict[str, Any]], seat: str, session: str, wanted: list[str]
) -> list[str]:
    """The skills in `wanted` that `seat` has not opened in this session since its last compaction."""
    got: set[Any] = set()
    for e in events:
        if e.get("by") != seat or e.get("session") != session:
            continue
        if e["op"] == "compacted":  # the session forgot what it read
            got.clear()
        elif e["op"] == "read":
            got.add(e.get("skill"))
    return [s for s in wanted if s not in got]


# How opened() counts a read, for the hold that names the skills a seat has not opened.
HOW_A_READ_COUNTS = "Read each file by its own path (your read tool or `cat <path>`). A loop over names is not counted."


def opened(tool: str, given: dict[str, Any], cwd: str = "", located: Located | None = None) -> list[str]:
    """The skills a tool call opens: by name, or by the path of a file it reads, in `cwd`. A command
    that only names the path (`ls`, `test -f`) opens nothing, nor does one of a file that is not there.
    `located` gives each command of a shell line with the folder it runs in, after any `cd` before it.
    A file is a skill's when it holds that skill's text: a CLI's own copy of the plugin counts, and a
    repo's skill of the same name does not."""
    name = str(given.get("skill") or "").split(":")[-1] if tool == "Skill" else ""
    files = [(str(given.get("file_path") or ""), Path(cwd))] if tool == "Read" else []
    if tool == "Bash":
        line = str(given.get("command") or "")
        commands = located(line, cwd) if located else ((w, Path(cwd)) for w, _ in simple_commands(line))
        files = [(f, at) for w, at in commands if Path(w[0]).name in READERS for f in w[1:]]
    paths = [at / os.path.expanduser(f) for f, at in files if f]
    return [
        s
        for s in roles.every()
        if Path(s).name == name
        or any(p.parts[-2:] == (Path(s).name, "SKILL.md") and same(p, roles.SKILLS / s / "SKILL.md") for p in paths)
    ]


def same(a: Path, b: Path) -> bool:
    """Whether files `a` and `b` are there and hold the same bytes."""
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def output(argv: list[str]) -> str:
    """What a command prints; nothing when it cannot run."""
    try:
        return subprocess.run(argv, capture_output=True, text=True, check=False).stdout
    except OSError:
        return ""


def left_running(worktree: str, seat: str | None, run: Path) -> list[str]:
    """The servers `seat` left up in `worktree`, as "pid name": processes that listen on a port, work
    in that folder, and have the seat's TEAM_SEAT and TEAM_RUN (with `seat` None, any seat's from any
    run, for a folder about to be removed). So a person's own server there never counts, nor do the
    tool servers a seat's CLI talks to over a pipe, nor the CLI itself."""
    above, pid = set(), str(os.getpid())
    while pid.isdigit() and pid not in above:
        above.add(pid)
        pid = output(["ps", "-o", "ppid=", "-p", pid]).strip()
    user = str(os.getuid())
    listening = output(["lsof", "-w", "-n", "-P", "-a", "-iTCP", "-sTCP:LISTEN", "-u", user, "-t"]).split()
    pids = [p for p in listening if p not in above]
    if not pids:
        return []
    try:
        roster = team.run_roster(run)
        harnesses = {roster.find(seat).harness} if seat else {a.harness for a in roster.agents}
    except (team.TeamError, pg.PgError, OSError):
        harnesses = set()
    root = Path(worktree).resolve()
    out = []
    pid = name = ""
    for line in output(["lsof", "-w", "-a", "-d", "cwd", "-p", ",".join(pids), "-Fpcn"]).splitlines():
        kind, value = line[:1], line[1:]
        if kind == "p":
            pid = value
        elif kind == "c":
            name = value
        elif kind == "n" and Path(value).is_relative_to(root) and started_by(pid, seat, run if seat else None):
            if not any(seat_cli(pid, h) for h in harnesses):
                out.append(f"{pid} {name}")
    return out


def _live_jobs(run: Path, ids: set[str]) -> list[tuple[str, float]]:
    """(ticket id, mtime) for each live `board ran --bg` or `board bg` log of `ids`. The ids tell the two names apart,
    as a ticket's own id may end in -bg."""
    jobs: str | None = None
    out: list[tuple[str, float]] = []
    for log in (run / "ran").glob("*.log"):
        raw = log.stem.rpartition("-")[0]  # <id>-<stamp> (board ran --bg) or <id>-bg-<stamp> (board bg)
        tid = raw if raw in ids else raw.removesuffix("-bg")
        if tid not in ids:
            continue
        jobs = jobs if jobs is not None else processes()
        if str(log) not in jobs:
            continue
        try:
            mtime = log.stat().st_mtime
        except OSError:
            continue
        out.append((tid, mtime))
    return out


def running(run: Path, mine: set[str], max_idle_sec: float | None = None) -> bool:
    """Whether a `board ran --bg` or `board bg` on one of `mine` still runs: a process still writes its log.
    A job that ended with no `ran` recorded (refused, killed) holds nothing back. When `max_idle_sec` is positive,
    a log whose mtime is at least that old no longer counts as active, so a hung job still surfaces."""
    now_ts = time.time()
    for _, mtime in _live_jobs(run, mine):
        if max_idle_sec is None or max_idle_sec <= 0 or now_ts - mtime < max_idle_sec:
            return True
    return False


def hung(run: Path, ids: set[str], max_idle_sec: float) -> dict[str, float]:
    """`ticket_id -> log_mtime` for every live `board bg` or `board ran --bg` job of `ids` whose log has not
    updated for at least `max_idle_sec` seconds."""
    if max_idle_sec <= 0:
        return {}
    now_ts = time.time()
    out: dict[str, float] = {}
    for tid, mtime in _live_jobs(run, ids):
        if now_ts - mtime >= max_idle_sec:
            out[tid] = min(out[tid], mtime) if tid in out else mtime
    return out


def next_hung_deadline(run: Path, ticket_ids: set[str], max_idle_sec: float, now_ts: float) -> float | None:
    """Seconds until the earliest live background job on `ticket_ids` crosses `max_idle_sec`, or None."""
    if not ticket_ids or max_idle_sec <= 0:
        return None
    waits = [
        max(1.0, max_idle_sec - (now_ts - mtime))
        for _, mtime in _live_jobs(run, ticket_ids)
        if now_ts - mtime < max_idle_sec
    ]
    return min(waits) if waits else None


def processes() -> str:
    """Every running process's command line."""
    try:
        return subprocess.run(["ps", "-axww", "-o", "args="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def started_by(pid: str, seat: str | None, run: Path | None) -> bool:
    """Whether process `pid` has `seat` (any seat, for None) and `run` (any run, for None) in its environment."""
    env = output(["ps", "eww", "-o", "command=", "-p", pid])
    found = {k: v for k, v in re.findall(r"(?<!\S)(TEAM_SEAT|TEAM_RUN)=(.*?)(?=\s+\w+=|\s*$)", env)}
    return (found.get("TEAM_SEAT") == seat if seat else bool(found.get("TEAM_SEAT"))) and (run is None or Path(found.get("TEAM_RUN", "")).resolve() == run.resolve())


def seat_cli(pid: str, harness: str) -> bool:
    """Only a foreground group leader with this plugin's launch arguments identifies a seat."""
    fields = output(["ps", "-ww", "-o", "pgid=,tpgid=,command=", "-p", pid]).split(None, 3)
    if len(fields) != 4 or fields[:2] != [pid, pid] or Path(fields[2]).name != harness:
        return False
    args = fields[3].strip()
    plugin = Path(__file__).resolve().parents[1]
    if {word.partition("=")[0] for word in args.split()} & {"-p", "--print", "exec", "app-server", "mcp-server", "--mode"}:
        return False
    if harness == "claude":
        return (args + " ").startswith(f"--plugin-dir {plugin} ")
    if harness == "pi":
        return (args + " ").startswith(f"-e {plugin}/hooks/pi.ts ")
    if harness == "agy":
        return args.endswith(f"--add-dir {plugin}/hooks/antigravity")
    return harness == "codex" and "--dangerously-bypass-hook-trust" in args.split() and (
        f"{plugin}/hooks/run team_guard.py" in args
    )
