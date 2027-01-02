#!/usr/bin/env python3
"""pg: the team's Postgres record, reached through the `psql` client (standard library only).
  pg.py migrate --dsn DSN       apply schema/NNN-*.sql files newer than the recorded version
  pg.py setup --lineup PATH     make the database the lineup's `store` names, if missing, and
                                bring its schema up to date (launch/mac --setup-db runs this)

Every value goes to psql as a variable (`--set name=value`) and is read in the SQL as `:'name'`,
which psql quotes as a literal; SQL text is fed on stdin, never built from values. A value over
64 KB would pass the operating system's limit on a command line, so it goes in a private temp file
that a `\\set name `cat FILE`` line reads instead; it is still a variable. psql is
$AGENT_TEAM_PSQL (default `psql`), run with -X -q -A -t and ON_ERROR_STOP, so a failed statement
is a PgError carrying psql's last error line. Exit 0 ok, 2 on any error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

SCHEMA = Path(__file__).resolve().parents[1] / "schema"
SETUP_HINT = (
    "is Postgres set up? run launch/server --setup-db on the server, launch/mac --setup-db on a Mac"
)
NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
AWAY = re.compile(r"connection to server at .* failed: ")  # never got through, at any of the host's addresses
# Turned away, and not by a server that is still starting up; the last two are libpq's own words.
REFUSED = re.compile(r"\b(FATAL|ERROR):(?! +the database system is )|does not support SSL|no password supplied")
AGAIN = 5  # seconds between two tries
BIG = 65536  # a value longer than this goes to psql through a file, not the command line
# postgresql@18 is keg-only: without the link there is no psql on PATH
NO_SERVER = ("on this Mac: brew install postgresql@18 && brew link --force postgresql@18 "
             "&& brew services start postgresql@18")


class PgError(Exception):
    pass


def psql(dsn: str, sql: str, values: dict[str, Any], single: bool = False) -> str:
    exe = shlex.split(os.environ.get("AGENT_TEAM_PSQL") or "psql")
    argv = [*exe, "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-d", dsn]
    if single:
        argv.append("-1")
    with tempfile.TemporaryDirectory(prefix="agent-team-psql-") as tmp:  # made 0700
        head = []
        for name, value in values.items():
            if not NAME.match(name):
                raise PgError(f"bad variable name {name!r}")
            text = "" if value is None else str(value)
            if len(text.encode()) <= BIG:  # the command line's limit is bytes
                argv.append(f"--set={name}={text}")
                continue
            path = Path(tmp) / name
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text + "\n")  # psql drops one trailing newline from a backtick's output
            head.append(f"\\set {name} `cat {shlex.quote(str(path))}`\n")
        waiting = False
        while True:
            try:
                r = subprocess.run(
                    argv + ["-f", "-"], input="".join(head) + sql, capture_output=True, text=True
                )
            except OSError as e:
                raise PgError(f"cannot run {exe[0]}: {e.strerror}; {SETUP_HINT}")
            # A store on another machine is away while that machine sleeps. Nothing ran if psql never got through, so
            # the same call is made again until it does.
            if r.returncode != 2 or not AWAY.search(r.stderr) or REFUSED.search(r.stderr) or not urlsplit(dsn).hostname:
                break
            if not waiting:
                waiting = True
                why = AWAY.split(r.stderr)[-1].splitlines()[0]
                print(f"waiting for the database on {urlsplit(dsn).hostname}: {why}", file=sys.stderr)
            time.sleep(AGAIN)
    if r.returncode:
        lines = [ln for ln in (r.stderr or r.stdout).splitlines() if ln.strip()]
        errs = [ln for ln in lines if re.search(r"\b(ERROR|FATAL|PANIC):", ln)]
        why = (errs or lines or [f"psql exited {r.returncode}"])[0 if errs else -1]
        why = re.sub(r"^psql:(<stdin>|-):\d+:\s*", "", why.strip())
        raise PgError(f"{why} ({SETUP_HINT})")
    return r.stdout


def rows(dsn: str, sql: str, **values: Any) -> list[dict[str, Any]]:
    """The rows of one query, as dicts."""
    wrapped = f"select coalesce(json_agg(q), '[]'::json) from (\n{sql.rstrip().rstrip(';')}\n) q;\n"
    out = psql(dsn, wrapped, values).strip()
    try:
        data = json.loads(out or "[]")
    except ValueError:
        raise PgError(f"psql returned something that is not JSON: {out[:200]!r}")
    return data if isinstance(data, list) else []


def run(dsn: str, sql: str, **values: Any) -> None:
    """Run statements in one transaction."""
    psql(dsn, sql, values, single=True)


def recorded(dsn: str) -> int:
    """The schema version, 0 for an empty database."""
    exists = rows(dsn, "select to_regclass('schema_version') is not null as e")
    if not (exists and exists[0]["e"]):
        return 0
    got = rows(dsn, "select coalesce(max(version), 0) as v from schema_version")
    return int(got[0]["v"]) if got else 0


def migrate(dsn: str, schema: Path = SCHEMA) -> list[int]:
    """Apply each schema/NNN-*.sql above the recorded version, in order, one transaction each."""
    have = recorded(dsn)
    done = []
    for path in sorted(schema.glob("[0-9][0-9][0-9]-*.sql")):
        n = int(path.name[:3])
        if n <= have:
            continue
        sql = path.read_text() + f"\ninsert into schema_version (version) values ({n});\n"
        run(dsn, sql)
        done.append(n)
    return done


def schema_line(applied: list[int]) -> str:
    return f"schema: applied {', '.join(map(str, applied))}" if applied else "schema: already current"


def setup(dsn: str) -> list[str]:
    """Make the DSN's database when it is missing (through the server's `postgres` database) and
    bring its schema up to date. Returns what it did, one line each."""
    parts = urlsplit(dsn)
    db = parts.path.lstrip("/")
    if not NAME.match(db):
        raise PgError(f"{dsn}: the database name must be lower case letters, digits and _")
    # urlunsplit drops the `//` of a DSN with no host (postgresql:///db), so build it here
    admin = f"{parts.scheme}://{parts.netloc}/postgres" + (f"?{parts.query}" if parts.query else "")
    try:
        have = rows(admin, "select 1 as x from pg_database where datname = :'db'", db=db)
    except PgError as e:
        why = str(e).removesuffix(f" ({SETUP_HINT})")
        raise PgError(f"no Postgres server answers for {dsn} ({why}); {NO_SERVER}")
    if have:
        done = [f"database {db}: already there"]
    else:
        psql(admin, 'create database :"db";', {"db": db})  # not in a transaction: it cannot be
        done = [f"creating database {db}"]
    return [*done, schema_line(migrate(dsn))]


def lineup_store(path: Path) -> str:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise PgError(f"cannot read {path}: {e}")
    store = data.get("store") if isinstance(data, dict) else None
    if not isinstance(store, str) or not store.strip():
        raise PgError(f"{path} names no store")
    return store.strip()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pg.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate", help="bring the schema up to date")
    m.add_argument("--dsn", required=True)
    s = sub.add_parser("setup", help="make the lineup's database if missing, then migrate it")
    s.add_argument("--lineup", required=True)
    args = p.parse_args(argv)
    try:
        if args.cmd == "setup":
            dsn = lineup_store(Path(args.lineup).expanduser())
            print("\n".join([*setup(dsn), f"ready: {dsn}"]))
            return 0
        print(schema_line(migrate(args.dsn)))
    except PgError as e:
        print(f"pg: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
