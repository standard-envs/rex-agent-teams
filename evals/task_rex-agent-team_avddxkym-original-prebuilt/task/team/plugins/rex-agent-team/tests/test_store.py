"""store.py on Postgres: comments are the team's and kept in order, and a team's run is found by
the Rex session its roster names."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import store


def make(tmp: Path, dsn: str, run_id: str, team: str = "mac") -> store.PgStore:
    return store.new_run(tmp / run_id, dsn, team, run_id, tmp / f"{team}.lock")


def test_a_run_the_database_will_not_take_leaves_no_folder(tmp_path, pg_dsn):
    make(tmp_path, pg_dsn, "r1")
    with pytest.raises(store.pg.PgError):
        store.new_run(tmp_path / "again", pg_dsn, "mac", "r1", tmp_path / "mac.lock")  # its id is taken
    assert not (tmp_path / "again").exists()


def test_a_run_whose_folder_cannot_be_made_leaves_no_row(tmp_path, pg_dsn, monkeypatch):
    def full(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store, "write_atomic", full)
    with pytest.raises(OSError):
        make(tmp_path, pg_dsn, "r1")
    assert "r1" not in store.run_ids(pg_dsn) and not (tmp_path / "r1").exists()


def test_a_folder_another_process_made_meanwhile_is_left_alone(tmp_path, pg_dsn, monkeypatch):
    theirs = tmp_path / "r1"
    real_run = store.PgStore._run

    def then_made(self, sql, **values):  # the folder appears between the check and the mkdir
        real_run(self, sql, **values)
        theirs.mkdir(exist_ok=True)
        (theirs / "keep").write_text("theirs")

    monkeypatch.setattr(store.PgStore, "_run", then_made)
    with pytest.raises(FileExistsError):
        make(tmp_path, pg_dsn, "r1")
    assert (theirs / "keep").read_text() == "theirs"
    assert "r1" not in store.run_ids(pg_dsn)


def test_comments_are_kept_in_order_per_ticket(tmp_path, pg_dsn):
    s = make(tmp_path, pg_dsn, "r1")
    s.append_comment("T1", "user", "Use the newest-first sort")
    s.append_comment("T2", "agent1", "on it")
    s.append_comment("T1", "agent1", "line one\nline two")
    got = s.comments("T1")
    assert [(c["by"], c["body"]) for c in got] == [
        ("user", "Use the newest-first sort"),
        ("agent1", "line one\nline two"),
    ]
    assert all(c["ticket"] == "T1" for c in got) and got[0]["n"] < got[1]["n"]
    every = s.comments()
    assert [c["ticket"] for c in every] == ["T1", "T2", "T1"]
    assert all(isinstance(datetime.fromisoformat(c["ts"]), datetime) for c in every)


def test_comments_are_the_teams_not_the_runs(tmp_path, pg_dsn):
    make(tmp_path, pg_dsn, "r1").append_comment("T1", "user", "first run")
    assert [c["body"] for c in make(tmp_path, pg_dsn, "r2").comments("T1")] == ["first run"]
    assert make(tmp_path, pg_dsn, "b1", team="server").comments() == []


def roster(sid: str, label: str = "Mac Orchestra") -> dict:
    return {"transport": "rex", "session": sid, "workspace": label, "agents": {}}


def test_run_for_session_prefers_the_id_then_the_newest_label(tmp_path, pg_dsn):
    make(tmp_path, pg_dsn, "r1").write_roster(roster("session:1"))
    make(tmp_path, pg_dsn, "r2").write_roster(roster("session:2"))
    make(tmp_path, pg_dsn, "b1", team="server").write_roster(roster("session:9"))

    find = lambda sid, label="Mac Orchestra": store.run_for_session(pg_dsn, "mac", sid, label)  # noqa: E731
    assert find("session:1") == tmp_path / "r1"  # by its id, though r2 is newer
    assert find("session:1", "Renamed") == tmp_path / "r1"  # the id outlives a relabel
    assert find("session:9") == tmp_path / "r2"  # the server's session:9 is not this team's
    assert find("session:9", "Another") is None
    (tmp_path / "r2" / "store.json").unlink()
    assert find("session:2") == tmp_path / "r1"  # a run whose folder is gone is skipped
    assert find(None, None) is None and find("", "") is None


def test_names_session_needs_an_id():
    assert store.names_session(roster("session:1"), "session:1")
    assert not store.names_session(roster("session:1"), "session:2")
    assert not store.names_session({"agents": {}}, "")  # no id on either side is no match
    assert not store.names_session({"session": "", "agents": {}}, "")


def test_run_ids_and_team_has_runs(tmp_path, pg_dsn):
    assert store.run_ids(pg_dsn) == set() and not store.team_has_runs(pg_dsn, "mac")
    make(tmp_path, pg_dsn, "r1")
    make(tmp_path, pg_dsn, "b1", team="server")
    assert store.run_ids(pg_dsn) == {"r1", "b1"}
    assert store.team_has_runs(pg_dsn, "mac") and not store.team_has_runs(pg_dsn, "other")


def test_two_teams_starting_in_the_same_minute_get_different_run_ids(tmp_path, pg_dsn, monkeypatch):
    import teamrun

    monkeypatch.setattr(teamrun, "STATE", tmp_path / "state")
    monkeypatch.setattr(teamrun, "new_run_id", lambda runs, now=None, taken=frozenset(), _f=teamrun.new_run_id:
                        _f(runs, datetime(2026, 11, 30, 18, 40), taken))
    (tmp_path / "state").mkdir()
    lineup = {"store": pg_dsn}
    first = teamrun.start(tmp_path / "l.json", {**lineup, "lineup": "server"}, b"{}")
    second = teamrun.start(tmp_path / "l.json", {**lineup, "lineup": "server-b"}, b"{}")
    assert (first.run.name, second.run.name) == ("2026-11-30-1840", "2026-11-30-1840-b")
    assert store.run_ids(pg_dsn) == {"2026-11-30-1840", "2026-11-30-1840-b"}


def test_an_id_another_machine_took_meanwhile_gives_the_next_one(tmp_path, pg_dsn, monkeypatch):
    import teamrun

    base = "2026-11-30-1840"
    monkeypatch.setattr(teamrun, "STATE", tmp_path / "state")
    monkeypatch.setattr(teamrun, "new_run_id", lambda runs, now=None, taken=frozenset(), _f=teamrun.new_run_id:
                        _f(runs, datetime(2026, 11, 30, 18, 40), taken))
    real, looks = store.run_ids, []

    def run_ids(dsn):  # the other machine takes the id just after this one's first look
        got = real(dsn)
        if not looks:
            make(tmp_path / "elsewhere", dsn, base, team="server-b")
        looks.append(got)
        return got

    monkeypatch.setattr(store, "run_ids", run_ids)
    st = teamrun.start(tmp_path / "l.json", {"store": pg_dsn, "lineup": "server"}, b"{}")
    assert st.run.name == f"{base}-b"
    assert [p.name for p in st.run.parent.iterdir()] == [f"{base}-b"]


def test_a_file_runs_logbook_rows_leave_out_the_tables_header(tmp_path):
    template = Path(__file__).resolve().parents[1] / "templates" / "team-run" / "logbook.md"
    text = template.read_text() + "\n| 11-27 10:00 | agent1 | started | T1 |\n"
    (tmp_path / "logbook.md").write_text(text)
    assert store.FileStore(tmp_path).log_rows(0) == ["| 11-27 10:00 | agent1 | started | T1 |"]
    (tmp_path / "logbook.md").write_text("| when | who | event | detail |\n|---|---|---|---|\n")
    assert store.FileStore(tmp_path).log_rows(0) == []


def test_a_minute_with_every_letter_taken_goes_on_to_two_letters(tmp_path):
    import teamrun

    base = "2026-11-30-1840"
    taken = {base, *(f"{base}-{c}" for c in "bcdefghijklmnopqrstuvwxyz")}
    now = datetime(2026, 11, 30, 18, 40)
    assert teamrun.new_run_id(tmp_path, now, taken) == f"{base}-aa"
    assert teamrun.new_run_id(tmp_path, now, taken | {f"{base}-aa"}) == f"{base}-ab"


def test_a_file_roster_saved_with_a_bom_is_read(tmp_path):
    roster = {"dir": "/repo", "agents": {"lead": {"role": "orchestrator"}}}
    (tmp_path / "agents.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(roster).encode())
    assert store.FileStore(tmp_path).roster_data() == roster


@pytest.mark.parametrize("on_pg", [True, False])
def test_a_resumed_session_is_kept_once_and_a_new_one_after_it(tmp_path, request, on_pg):
    st = make(tmp_path, request.getfixturevalue("pg_dsn"), "r1") if on_pg else store.FileStore(tmp_path)
    for sid in ("a", "b", "a"):  # b came with a /clear; a was then resumed
        st.add_session("agent3", sid)
    st.add_session("orchestrator", "a")
    if on_pg:
        got = st._rows("select seat, session_id from sessions order by started, session_id")
        rows = [(r["seat"], r["session_id"]) for r in got]
    else:
        rows = [(r["seat"], r["session_id"]) for r in map(json.loads, (tmp_path / "sessions.jsonl").read_text().splitlines())]
    assert rows == [("agent3", "a"), ("agent3", "b"), ("orchestrator", "a")]


def test_a_session_file_cut_mid_character_still_takes_sessions(tmp_path):
    (tmp_path / "sessions.jsonl").write_bytes(b'{"seat": "agent3", "session_id": "a"}\n{"seat": "\xc3')
    st = store.FileStore(tmp_path)
    st.add_session("agent3", "a")
    st.add_session("agent3", "b")
    lines = (tmp_path / "sessions.jsonl").read_bytes().splitlines()
    assert len(lines) == 3 and json.loads(lines[2])["session_id"] == "b"
