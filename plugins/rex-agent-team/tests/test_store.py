"""store.py: what a run on files keeps, and which run a Rex session belongs to."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import store


def roster(sid: str, label: str = "Mac Orchestra") -> dict:
    return {"transport": "rex", "session": sid, "workspace": label, "agents": {}}


def test_names_session_needs_an_id():
    assert store.names_session(roster("session:1"), "session:1")
    assert not store.names_session(roster("session:1"), "session:2")
    assert not store.names_session({"agents": {}}, "")  # no id on either side is no match
    assert not store.names_session({"session": "", "agents": {}}, "")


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


def test_a_resumed_session_is_kept_once_and_a_new_one_after_it(tmp_path):
    st = store.FileStore(tmp_path)
    for sid in ("a", "b", "a"):  # b came with a /clear; a was then resumed
        st.add_session("agent3", sid)
    st.add_session("orchestrator", "a")
    rows = [(r["seat"], r["session_id"]) for r in map(json.loads, (tmp_path / "sessions.jsonl").read_text().splitlines())]
    assert rows == [("agent3", "a"), ("agent3", "b"), ("orchestrator", "a")]


def test_a_session_file_cut_mid_character_still_takes_sessions(tmp_path):
    (tmp_path / "sessions.jsonl").write_bytes(b'{"seat": "agent3", "session_id": "a"}\n{"seat": "\xc3')
    st = store.FileStore(tmp_path)
    st.add_session("agent3", "a")
    st.add_session("agent3", "b")
    lines = (tmp_path / "sessions.jsonl").read_bytes().splitlines()
    assert len(lines) == 3 and json.loads(lines[2])["session_id"] == "b"
