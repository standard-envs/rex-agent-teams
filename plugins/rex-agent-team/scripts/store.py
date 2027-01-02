"""store: where a run's record lives, behind one interface that board.py and team.py use.

A run is a folder (RUN_DIR, TEAM_RUN). Without a store.json in it, the record is the folder's own
files, as it always was (FileStore): tickets.jsonl, agents.json, messages.jsonl, logbook.md,
ledger.jsonl, and the board views. With one, the record is a Postgres database shared by every run
of the same team (PgStore), and the folder is only scratch: store.json, lineup.json, brief.md, and
msgs/ for long messages that seats read as files. store.json is

    {"store": "<postgres dsn>", "team": "<lineup name>", "run": "<run id>", "lock": "<path>"}

and `lock` is one file for the whole team, so seats of any run take turns writing the board.
Events, ledger rows and messages keep their file shapes as JSON bodies, so callers parse both
stores the same way.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import pg

STORE_FILE = "store.json"


def log_row(when: datetime, seat: str, pr: str | int | None, event: str, detail: str) -> str:
    """One logbook row as logbook.md holds it."""

    def cell(s: str) -> str:
        return s.replace("|", "/").strip()

    who = f"{seat} · PR {pr}" if pr else seat
    return f"| {when.strftime('%m-%d %H:%M')} | {cell(who)} | {cell(event)} | {cell(detail)} |"


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def torn_tail(path: Path) -> bool:
    """Whether the file's last byte is not a newline (a writer stopped mid-record)."""
    try:
        with path.open("rb") as f:
            f.seek(-1, os.SEEK_END)
            return f.read(1) != b"\n"
    except OSError:  # missing or empty
        return False


def append_lines(path: Path, records: list[Any], sync: bool = False) -> None:
    with path.open("a") as f:
        if torn_tail(path):  # a writer died mid-line: keep its fragment on a line of its own
            f.write("\n")
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        f.flush()
        if sync:
            os.fsync(f.fileno())


class FileStore:
    """The run folder's own files."""

    pg = False
    writes_views = True
    run_id = None  # the folder holds one run's events, so none is marked

    def __init__(self, run: Path):
        self.run = run

    def lock_path(self) -> Path:
        return self.run / "locks" / "board.lock"

    def event_lines(self, ticket: str | None = None) -> list[str]:
        """Every line of the log: a file has no way to read one `ticket`'s alone."""
        path = self.run / "tickets.jsonl"
        if not path.exists():
            return []
        return path.read_text().split("\n")  # not splitlines(): U+2028 can sit inside a record

    def append_events(self, events: list[dict[str, Any]]) -> None:
        append_lines(self.run / "tickets.jsonl", events, sync=True)

    def _grades(self) -> dict[str, list[dict[str, Any]]]:
        path = self.run / "grades.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def grades(self, ticket: str) -> list[dict[str, Any]]:
        """The entries board.py's `graded` made for `ticket`, one per agent, a replaced one before its successor."""
        return self._grades().get(ticket, [])

    def save_grades(self, ticket: str, results: list[dict[str, Any]]) -> None:
        text = json.dumps(self._grades() | {ticket: results}, indent=1, ensure_ascii=False)
        write_atomic(self.run / "grades.json", text + "\n")

    def master(self) -> list[dict[str, Any]]:
        return []  # only a Postgres record is copied to the Mac, where the lanes' grades are added up

    def roster_data(self) -> Any:
        """agents.json as parsed JSON; None when missing or unreadable."""
        try:
            return json.loads((self.run / "agents.json").read_bytes())  # bytes: a BOM is read, as team reads it
        except (OSError, ValueError):
            return None

    def other_sessions(self) -> set[str]:
        """The Rex session ids that the rosters of the runs beside this one recorded."""
        out: set[str] = set()
        for path in self.run.parent.glob("*/agents.json"):
            if path.parent.name == self.run.name:
                continue
            try:
                sid = json.loads(path.read_text()).get("session")
            except (OSError, ValueError, AttributeError):  # unreadable, or not an object
                continue
            if sid:
                out.add(sid)
        return out

    def append_message(self, entry: dict[str, Any]) -> None:
        with (self.run / "messages.jsonl").open("a") as f:
            f.write(json.dumps(entry) + "\n")

    def ledger_lines(self) -> list[tuple[str, str]]:
        """(label for errors, JSON text) per ledger line."""
        path = self.run / "ledger.jsonl"
        lines = path.read_text().split("\n")  # not splitlines(): U+2028 can sit inside a record
        return [(f"{path.name} line {i}", ln) for i, ln in enumerate(lines, 1)]

    def append_ledger(self, row: dict[str, Any]) -> None:
        append_lines(self.run / "ledger.jsonl", [row])

    def add_session(self, seat: str, session: str) -> None:
        """A CLI session the seat started, a line of sessions.jsonl; a resumed one keeps its first line."""
        path, row = self.run / "sessions.jsonl", {"seat": seat, "session_id": session}
        try:
            seen = path.read_text(errors="replace").split("\n")  # a write cut mid-character spoils only its line
        except OSError:
            seen = []
        for ln in seen:
            try:
                if {k: json.loads(ln).get(k) for k in row} == row:
                    return
            except (ValueError, AttributeError):  # a torn or foreign line
                continue
        append_lines(path, [{**row, "started": datetime.now().astimezone().isoformat()}])

    def log_rows(self, n: int) -> list[str]:
        try:
            lines = (self.run / "logbook.md").read_text().split("\n")
        except OSError:
            return []
        header = re.compile(r"^\|\s*(when|time)\s*\|", re.IGNORECASE)  # the table's header row
        rows = [ln for ln in lines if ln.startswith("| ") and not header.match(ln)]
        rows = [ln for ln in rows if not set(ln.replace("|", "").strip()) <= {"-", " "}]
        return rows[-n:] if n else rows

    def clear_shutdowns(self) -> None:
        pass


class PgStore:
    """The team's Postgres database; the run folder is scratch."""

    pg = True
    writes_views = False

    def __init__(self, run: Path, dsn: str, team: str, run_id: str, lock: Path):
        self.run, self.dsn, self.team, self.run_id, self.lock = run, dsn, team, run_id, lock

    def _rows(self, sql: str, **values: Any) -> list[dict[str, Any]]:
        return pg.rows(self.dsn, sql, team=self.team, run=self.run_id, **values)

    def _run(self, sql: str, **values: Any) -> None:
        pg.run(self.dsn, sql, team=self.team, run=self.run_id, **values)

    def lock_path(self) -> Path:
        return self.lock

    def event_lines(self, ticket: str | None = None) -> list[str]:
        """The team's events, every run's, each with the `run_id` it was recorded in: one ticket's when named,
        found without an index (0.1 s over 23,000 events on a busy lane, 2026-12-26)."""
        got = self._rows(
            "select body, run_id from events where team = :'team' "
            "and (:'ticket' = '' or body->>'id' = :'ticket') order by n",
            ticket=ticket or "",
        )
        return [json.dumps({**r["body"], "run_id": r["run_id"]}, ensure_ascii=False) for r in got]

    def append_events(self, events: list[dict[str, Any]]) -> None:
        self._run(
            "insert into events (team, run_id, body) "
            "select :'team', :'run', e.value "
            "from jsonb_array_elements(:'evs'::jsonb) with ordinality as e(value, i) order by e.i;",
            evs=json.dumps(events, ensure_ascii=False),
        )

    def grades(self, ticket: str) -> list[dict[str, Any]]:
        got = self._rows("select results from grades where team = :'team' and ticket = :'ticket'", ticket=ticket)
        return got[0]["results"] if got else []

    def save_grades(self, ticket: str, results: list[dict[str, Any]]) -> None:
        self._run(
            "insert into grades (team, ticket, run_id, results) values (:'team', :'ticket', :'run', :'results'::jsonb) "
            "on conflict (team, ticket) do update "
            "set run_id = excluded.run_id, results = excluded.results, updated_at = now();",
            ticket=ticket, results=json.dumps(results, ensure_ascii=False),
        )

    def master(self) -> list[dict[str, Any]]:
        """Every lane's grades by model, as the Mac last sent them, the best average first."""
        return self._rows("select * from master_grades order by average desc, model")

    def say_of_model(self, model: str, what: str, text: str, by: str) -> None:
        """What a model was `good_at` or `bad_at` in this run: a note, since the Mac copies those, and update_master
        there puts what every run said of the model together. Said again in one run, it replaces what that run said."""
        self._note(f"{what}:{model} {self.run_id}", text, by)

    def sort_work(self, name: str, into: str, by: str) -> None:
        """Make the type of work `name` another name for `into`, in every lane's grades: a note, for update_master."""
        self._note(f"work:{self.run_id}:{name}", into, by)

    def rate(self, given: dict[str, Any], by: str) -> None:
        """Save the person's own grade of work any lane did ({lane, run, ticket, attempt, points, why}; no ticket: of the
        whole run), in place of the one they gave it here before: a note, for update_master."""
        self._note("rated:" + ":".join(str(given[k]) for k in ("lane", "run", "ticket", "attempt")), given, by)

    def ratings(self) -> list[dict[str, Any]]:
        """The person's own grades given on this team's board: {value, ts}."""
        return self._rows("select value, ts from notes where team = :'team' and key like 'rated:%'")

    def _note(self, key: str, value: Any, by: str) -> None:
        self._run(
            "insert into notes (team, key, value, by) values (:'team', :'key', :'value'::jsonb, :'by') "
            "on conflict (team, key) do update set value = excluded.value, by = excluded.by, ts = now();",
            key=key, value=json.dumps(value, ensure_ascii=False), by=by,
        )

    def roster_data(self) -> dict[str, Any] | None:
        got = self._rows(
            "select r.roster, coalesce((select json_agg(json_build_object('tab', s.tab, "
            "'body', s.body) order by s.ord, s.tab) from seats s "
            "where s.team = r.team and s.run_id = r.id), '[]') as seats "
            "from runs r where r.id = :'run'"
        )
        if not got:
            return None
        top = got[0]["roster"] if isinstance(got[0]["roster"], dict) else {}
        return {**top, "agents": {s["tab"]: s["body"] for s in got[0]["seats"]}}

    def write_roster(self, data: dict[str, Any]) -> None:
        """Make the run's seats and roster top level match `data` (agents.json's shape). A seat of
        this run that `data` no longer lists leaves the run (its row and history stay)."""
        agents = data.get("agents") or {}
        if isinstance(agents, list):
            agents = {str(a.get("tab_title")): a for a in agents if isinstance(a, dict)}
        seats = [{"tab": t, "ord": i, "body": a} for i, (t, a) in enumerate(agents.items())]
        top = {k: v for k, v in data.items() if k != "agents"}
        self._run(
            "update runs set roster = :'top'::jsonb where id = :'run';\n"
            "update seats set run_id = null where team = :'team' and run_id = :'run' "
            "and not (tab = any (select jsonb_array_elements_text(:'tabs'::jsonb)));\n"
            "insert into seats (team, tab, run_id, ord, body) "
            "select :'team', s->>'tab', :'run', (s->>'ord')::int, s->'body' "
            "from jsonb_array_elements(:'seats'::jsonb) s "
            "on conflict (team, tab) do update set "
            "started = case when seats.run_id is distinct from excluded.run_id "
            "then now() else seats.started end, "
            "run_id = excluded.run_id, ord = excluded.ord, body = excluded.body, last_seen = now();",
            top=json.dumps(top, ensure_ascii=False),
            tabs=json.dumps(list(agents)),
            seats=json.dumps(seats, ensure_ascii=False),
        )

    def other_sessions(self) -> set[str]:
        """The Rex session ids that the other runs of this team recorded."""
        got = self._rows(
            "select roster->>'session' as sid from runs "
            "where team = :'team' and id <> :'run' and roster->>'session' is not null"
        )
        return {r["sid"] for r in got}

    def append_message(self, entry: dict[str, Any]) -> None:
        self._run(
            "insert into messages (team, run_id, body) values (:'team', :'run', :'b'::jsonb);",
            b=json.dumps(entry, ensure_ascii=False),
        )

    def ledger_lines(self) -> list[tuple[str, str]]:
        got = self._rows("select n, body from ledger where team = :'team' order by n")
        return [(f"ledger row {r['n']}", json.dumps(r["body"], ensure_ascii=False)) for r in got]

    def append_ledger(self, row: dict[str, Any]) -> None:
        self._run(
            "insert into ledger (team, run_id, body) values (:'team', :'run', :'b'::jsonb);",
            b=json.dumps(row, ensure_ascii=False),
        )

    def append_log(self, seat: str, event: str, detail: str, pr: str | None) -> None:
        self._run(
            "insert into logbook (team, run_id, seat, event, detail, pr) "
            "values (:'team', :'run', :'seat', :'event', :'detail', nullif(:'pr', ''));",
            seat=seat, event=event, detail=detail, pr=pr or "",
        )

    def clear_shutdowns(self) -> None:
        """Mark any active manual shutdown requests for this run as canceled in logbook."""
        self._run(
            "insert into logbook (team, run_id, seat, event, detail) "
            "select :'team', :'run', 'minder', 'shutdown-canceled', detail from ("
            "select distinct on (detail) detail, event from logbook "
            "where run_id = :'run' and event in ('shutdown-requested', 'shutdown-canceled') "
            "order by detail, ts desc, n desc"
            ") latest where event = 'shutdown-requested';"
        )

    def log_rows(self, n: int) -> list[str]:
        got = self._rows(
            "select * from (select n, ts, seat, event, detail, pr from logbook "
            "where team = :'team' order by n desc limit nullif(:'n', '0')::int) t order by n",
            n=str(n),
        )
        return [
            log_row(datetime.fromisoformat(r["ts"]).astimezone(), r["seat"], r["pr"],
                    r["event"], r["detail"])
            for r in got
        ]

    def add_session(self, seat: str, session: str) -> None:
        """A CLI session the seat started; a resumed one keeps its first row."""
        self._run(
            "insert into sessions (team, run_id, seat, session_id) values (:'team', :'run', :'seat', :'sid') "
            "on conflict do nothing;",
            seat=seat, sid=session,
        )

    def append_comment(self, ticket: str, by: str, body: str) -> None:
        self._run(
            "insert into comments (team, run_id, ticket, by, body) "
            "values (:'team', :'run', :'ticket', :'by', :'body');",
            ticket=ticket, by=by, body=body,
        )

    def comments(self, ticket: str | None = None) -> list[dict[str, Any]]:
        """The team's comments, oldest first: one ticket's when named. Each has n, ts (ISO text),
        by, ticket and body."""
        return self._rows(
            "select n, ts, by, ticket, body from comments where team = :'team' "
            "and (:'ticket' = '' or ticket = :'ticket') order by n",
            ticket=ticket or "",
        )

    def has_run_comment(self) -> bool:
        """Whether anyone has commented in this run; comments carried from a team's earlier runs do not count."""
        return bool(self._rows("select 1 as x from comments where team = :'team' and run_id = :'run' limit 1"))


def store_for(run: Path) -> FileStore | PgStore:
    cfg = run / STORE_FILE
    if not cfg.is_file():
        return FileStore(run)
    try:
        data = json.loads(cfg.read_text())
        return PgStore(run, data["store"], data["team"], data["run"], Path(data["lock"]))
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise pg.PgError(f"{cfg} is not a usable store file ({e})")


def new_run(scratch: Path, dsn: str, team: str, run_id: str, lock: Path,
            roster_top: dict[str, Any] | None = None) -> PgStore:
    """Make a Postgres-backed run: its `runs` row, then its scratch folder, store.json and msgs/. The
    row comes first, so a run the database would not take leaves no folder to be mistaken for one."""
    if scratch.exists():
        raise FileExistsError(f"{scratch} already exists")
    lock.parent.mkdir(parents=True, exist_ok=True)
    s = PgStore(scratch, dsn, team, run_id, lock)
    s._run(
        "insert into runs (id, team, scratch, roster) values (:'run', :'team', :'scratch', :'top'::jsonb);",
        scratch=str(scratch), top=json.dumps(roster_top or {}),
    )
    made = False
    try:
        scratch.mkdir(parents=True)  # fails if another process made it meanwhile, which is then not ours
        made = True
        (scratch / "msgs").mkdir()
        write_atomic(scratch / STORE_FILE, json.dumps(
            {"store": dsn, "team": team, "run": run_id, "lock": str(lock)}, indent=2) + "\n")
    except OSError:  # undone, row and folder, so the id is free and a retry starts clean
        if made:
            shutil.rmtree(scratch, ignore_errors=True)
        with contextlib.suppress(pg.PgError):  # a lane's login may not delete: its row stays, and the disk's error is what shows
            s._run("delete from runs where id = :'run';")
        raise
    return s


def run_ids(dsn: str) -> set[str]:
    """Every run id in the database, of any team: an id is the runs table's key."""
    return {r["id"] for r in pg.rows(dsn, "select id from runs")}


def run_for_lanes(dsn: str, team: str, title: str, label: str, root: Path) -> Path | None:
    """The scratch folder of the team's newest run of the lanes workspace with this title, in a
    session of this label, under `root`. Only a folder that still holds its store.json counts."""
    got = pg.rows(
        dsn,
        "select scratch from runs where team = :'team' and roster->>'lanes_workspace' = :'title' "
        "and roster->>'lanes_session' = :'label' order by started desc, id desc",
        team=team, title=title, label=label,
    )
    runs = (Path(r["scratch"]) for r in got)
    return next((p for p in runs if p.parent == root and (p / STORE_FILE).is_file()), None)


def team_has_runs(dsn: str, team: str) -> bool:
    return bool(pg.rows(dsn, "select 1 as x from runs where team = :'team' limit 1", team=team))


def names_session(roster: dict[str, Any], sid: str | None) -> bool:
    """Whether a roster names this live Rex session by its id. Rex never hands an id out again,
    so the id alone is the session, whatever its label is now."""
    return bool(sid) and roster.get("session") == sid


def run_for_session(dsn: str, team: str, sid: str | None, label: str | None) -> Path | None:
    """The scratch folder of the team's run whose roster names this Rex session: the run that
    recorded its id, else the newest that recorded its label (`workspace`: the session was closed
    and made again under the same label). Only a folder that still holds its store.json counts."""
    got = pg.rows(
        dsn,
        "select scratch from runs where team = :'team' "
        "and (roster->>'session' = nullif(:'sid', '') "
        "or roster->>'workspace' = nullif(:'label', '')) "
        "order by coalesce(roster->>'session' = nullif(:'sid', ''), false) desc, "
        "started desc, id desc",
        team=team, sid=sid or "", label=label or "",
    )
    for r in got:
        folder = Path(r["scratch"])
        if (folder / STORE_FILE).is_file():
            return folder
    return None
