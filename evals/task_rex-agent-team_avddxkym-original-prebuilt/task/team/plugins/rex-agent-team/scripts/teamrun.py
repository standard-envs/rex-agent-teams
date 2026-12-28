"""teamrun: a team run whose record is in Postgres, for a lineup that names a `store` (the Linux server).

A run is one start of the seats. Its scratch folder is STATE/<team>/runs/<run id>, where STATE is
$AGENT_TEAM_STATE or ~/.local/state/rex-agent-team and the run id is the local start time
(%Y-%m-%d-%H%M, then -b, -c, ... when taken). The folder holds store.json, lineup.json, msgs/, the
shared templates and the lineup's own over them; everything else is in the database, which rolls across
runs. Every seat is started with TEAM_SEAT and TEAM_RUN (the scratch folder), so board.py and
team.py find the run with no flags.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
from datetime import datetime
from itertools import count, product
from pathlib import Path
from string import ascii_lowercase
from typing import Any, Iterator

import pg
import store
from team import write_templates

STATE = Path(os.environ.get("AGENT_TEAM_STATE") or Path.home() / ".local/state/rex-agent-team")
PLUGIN = Path(__file__).resolve().parents[1]


def names(base: str, first: str) -> Iterator[str]:
    """`base`, then `base-<letter>` from `first` on, then -aa, -ab, ... without end."""
    yield base
    for width in count(1):
        for letters in product(ascii_lowercase, repeat=width):
            if width > 1 or letters[0] >= first:
                yield f"{base}-{''.join(letters)}"


def new_run_id(runs: Path, now: datetime | None = None, taken: set[str] = frozenset()) -> str:
    """The first free id for this minute: no folder in `runs` and not in `taken` (the ids already
    in the database, where every team that shares it has its runs)."""
    base = (now or datetime.now()).strftime("%Y-%m-%d-%H%M")
    return next(n for n in names(base, "b") if not (runs / n).exists() and n not in taken)


def templates_dir(lineup_path: Path, lineup: dict[str, Any]) -> Path | None:
    t = lineup.get("templates")
    return (lineup_path.parent / t).resolve() if t else None


def fill(src: Path, dst: Path, values: dict[str, str]) -> None:
    """Copy each file of `src` into `dst`, with every {{name}} replaced by its value."""
    for f in sorted(src.iterdir()):
        if f.is_file():
            text = f.read_text()
            for k, v in values.items():
                text = text.replace("{{" + k + "}}", v)
            (dst / f.name).write_text(text)


def start(lineup_path: Path, lineup: dict[str, Any], seats_json: bytes) -> store.PgStore:
    """Make a new run: scratch folder, `runs` row, lineup.json, the shared templates (team.toml,
    brief.md, ...) and the lineup's own, which replace a shared file of the same name."""
    team = str(lineup["lineup"])
    runs = STATE / team / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    dsn = str(lineup["store"])
    # Run ids are the database's key across teams: two teams starting here in the same minute take
    # this lock in turn, and each skips the ids the other already holds. A team on another machine
    # does not see the lock, so an id it took meanwhile means trying the next.
    with (STATE / "run-id.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        while True:
            rid = new_run_id(runs, taken=store.run_ids(dsn))
            try:
                st = store.new_run(runs / rid, dsn, team, rid, STATE / team / "board.lock",
                                   {"transport": "rex", "run": rid})
                break
            except pg.PgError:
                if rid not in store.run_ids(dsn):
                    raise
    (st.run / "lineup.json").write_bytes(seats_json)
    write_templates(st.run)
    src = templates_dir(lineup_path, lineup)
    if src and src.is_dir():
        url = board_url(lineup)
        fill(src, st.run, {
            "plugin": str(PLUGIN),
            "source_plugin": str(src.parents[1]),
            "run": str(st.run),
            "run_id": rid,
            "team": team,
            "board_url": url if url.startswith("http") else "(no board: " + url + ")",
        })
    return st


def tailnet() -> tuple[str, str] | str:
    """(this machine's tailnet IPv4, its tailnet DNS name), or why there is none."""
    try:
        ip = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=10)
        st = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"tailscale is not available: {e}"
    if ip.returncode or not ip.stdout.strip():
        return "tailscale has no IPv4 address here; is it up?"
    try:
        host = json.loads(st.stdout)["Self"]["DNSName"].rstrip(".")
    except (ValueError, KeyError, TypeError):
        host = ""
    return ip.stdout.split()[0], host or ip.stdout.split()[0]


def board_url(lineup: dict[str, Any]) -> str:
    """The board's URL, or why it is not served (a string not starting with http)."""
    tn = tailnet()
    if isinstance(tn, str):
        return tn
    return f"http://{tn[1]}:{int(lineup.get('board_port') or 8897)}/"
