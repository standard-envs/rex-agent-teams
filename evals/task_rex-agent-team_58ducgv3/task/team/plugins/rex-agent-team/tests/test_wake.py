"""wake.py: a one-byte nudge over a named pipe in the run's locks/ folder, and the writers that send it."""

from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
for folder in ("scripts", "hooks"):
    sys.path.insert(0, str(PLUGIN / folder))
import board
import inbox
import store
import team
import team_stop
import wake
from test_board_rules import ROSTER, b, run  # noqa: F401  (run is a fixture)

ORCH = ("--seat", "orchestrator")


@contextlib.contextmanager
def within(seconds: float):
    """Fail the test, not hang it, when a call that must never wait does."""

    def late(*_: object) -> None:
        raise AssertionError(f"still waiting after {seconds}s")

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


@pytest.fixture
def watchers(run):
    """The read ends a minder and a PR queue would hold; `watchers(name)` is what that one was nudged with since last asked."""
    opened = {name: wake.open_fifo(run, name) for name in ("minder", "pr_queue")}
    yield lambda name: wake.wait(opened[name][0], 0)
    for rfd, wfd in opened.values():
        wake.close_fifo(rfd, wfd)


def both(watchers) -> tuple[set[str], set[str]]:
    return watchers("minder"), watchers("pr_queue")


# ---------------------------------------------------------------------------------------- the primitive


def test_wake_nudge_fails_open_without_reader(run):
    with within(0.1):
        wake.nudge(run, "minder", b"b")  # no locks/ folder
        assert not (run / "locks").exists()  # a nudge makes nothing
        (run / "locks").mkdir()
        wake.nudge(run, "minder", b"b")  # no FIFO
        assert list((run / "locks").iterdir()) == []
        os.mkfifo(wake.fifo_path(run, "minder"))
        wake.nudge(run, "minder", b"b")  # a FIFO nobody reads


def test_wake_nudge_does_not_wait_on_a_full_pipe(run):
    rfd, wfd = wake.open_fifo(run, "minder")
    try:
        with contextlib.suppress(BlockingIOError):
            while True:
                os.write(wfd, b"x" * 4096)  # until the pipe is full
        with within(0.1):
            wake.nudge(run, "minder", b"b")
    finally:
        wake.close_fifo(rfd, wfd)


def test_wake_fifo_wakes_immediately_and_coalesces_burst(run):
    rfd, wfd = wake.open_fifo(run, "minder")
    try:
        for i in range(100):
            wake.nudge(run, "minder", (b"b", b"m", b"t")[i % 3])
        start = time.monotonic()
        assert wake.wait(rfd, 5.0) == {"b", "m", "t"}
        assert time.monotonic() - start < 0.1
        assert wake.wait(rfd, 0) == set()  # that one wait took the whole burst
    finally:
        wake.close_fifo(rfd, wfd)


def test_wake_drain_stops_at_end_of_file():
    rfd, wfd = os.pipe()
    os.write(wfd, b"bm")
    os.close(wfd)  # a read now ends with b"" instead of waiting
    try:
        with within(0.5):
            assert wake.drain(rfd) == {"b", "m"}
    finally:
        os.close(rfd)


def test_wake_wait_returns_as_soon_as_a_writer_nudges(run):
    rfd, wfd = wake.open_fifo(run, "minder")
    try:
        threading.Timer(0.05, wake.nudge, (run, "minder", b"m")).start()
        start = time.monotonic()
        assert wake.wait(rfd, 5.0) == {"m"}
        assert 0.04 <= time.monotonic() - start < 1.0
    finally:
        wake.close_fifo(rfd, wfd)


def test_wake_fifo_timeout_and_non_fifo_replacement(run):
    (run / "locks").mkdir()
    path = wake.fifo_path(run, "minder")
    path.write_text("left behind by something else")
    rfd, wfd = wake.open_fifo(run, "minder")
    try:
        assert stat.S_ISFIFO(path.stat().st_mode)
        start = time.monotonic()
        assert wake.wait(rfd, 0.05) == set()
        assert time.monotonic() - start >= 0.04
        wake.nudge(run, "minder", b"b")  # its writer is gone again at once: that is no end of file
        assert wake.wait(rfd, 0.05) == {"b"}
        start = time.monotonic()
        assert wake.wait(rfd, 0.05) == set()
        assert time.monotonic() - start >= 0.04
    finally:
        wake.close_fifo(rfd, wfd)
    rfd, wfd = wake.open_fifo(run, "minder")  # a watcher that starts again finds its FIFO there
    try:
        wake.nudge(run, "minder", b"t")
        assert wake.wait(rfd, 0.05) == {"t"}
    finally:
        wake.close_fifo(rfd, wfd)


# ------------------------------------------------------------------------------------------ the writers


def test_board_change_nudges_minder_and_pr_queue_selectively(run, watchers):
    assert b(run, "add", "work", "--class", "build", *ORCH) == 0
    assert both(watchers) == ({"b"}, set())
    assert b(run, "take", "T1", "--seat", "agent2") == 0
    assert both(watchers) == ({"b"}, set())
    assert b(run, "note", "T1", "still going", "--seat", "agent2") == 0
    assert both(watchers) == (set(), set())
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent2") == 0
    assert both(watchers) == ({"b"}, {"p"})
    assert b(run, "note", "T1", "pushed again", "--pr", "7", "--seat", "agent2") == 0
    assert both(watchers) == (set(), {"p"})


@pytest.mark.parametrize("writes_views", [True, False])  # a Postgres run draws its page from the store
def test_board_change_nudges_after_it_lets_go_of_the_board_lock(run, monkeypatch, writes_views):
    class Kept(store.FileStore):
        pass

    Kept.writes_views = writes_views
    monkeypatch.setattr(board.store, "store_for", lambda run: Kept(run))
    monkeypatch.setenv("BOARD_LOCK_WAIT", "0.2")
    free = []

    def probe(where: Path, events: list[dict]) -> None:
        with board.locked(where):  # a BoardError, as a change that still holds the lock
            free.append([e["op"] for e in events])

    monkeypatch.setattr(wake, "nudge_events", probe)
    assert b(run, "add", "work", "--class", "build", *ORCH) == 0
    assert free == [["add"]]


def test_team_hold_and_inbox_post_nudge_minder(run, watchers):
    row = {"to": "agent2", "from": "orchestrator", "text": "go on", "log": None, "pr": None}
    assert team.hold(run, row).is_file()
    assert both(watchers) == ({"m"}, set())
    mid = inbox.post(run, "agent2", "orchestrator", "go on")
    assert both(watchers) == ({"m"}, set())
    assert inbox.withdraw(run, "agent2", mid)
    assert both(watchers) == (set(), set())  # typing it is not news for the minder
    inbox.requeue(run, "agent2", mid)
    assert both(watchers) == ({"m"}, set())


def test_a_writers_nudge_comes_after_its_record_is_written(run, monkeypatch):
    seen = []

    def probe(where: Path, name: str, reason: bytes = b"1") -> None:
        held = len(list((where / "when-idle" / "agent2").glob("*.json")))
        seen.append((reason, held, [m["state"] for _, m in inbox.messages(where, "agent2")]))

    monkeypatch.setattr(wake, "nudge", probe)
    team.hold(run, {"to": "agent2", "from": "orchestrator", "text": "go on", "log": None, "pr": None})
    assert seen.pop() == (b"m", 1, [])
    mid = inbox.post(run, "agent2", "orchestrator", "go on")
    assert seen.pop() == (b"m", 1, ["queued"])
    inbox.withdraw(run, "agent2", mid)
    inbox.requeue(run, "agent2", mid)
    assert seen.pop() == (b"m", 1, ["queued"])  # not the "delivered" it was a moment before
    assert seen == []


def test_team_stop_nudges_minder(run, watchers, monkeypatch, capsys):
    monkeypatch.setattr(team_stop, "check", lambda run, seat, call: None)
    monkeypatch.setenv("TEAM_RUN", str(run))
    monkeypatch.setenv("TEAM_SEAT", "agent2")

    def stop() -> str:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": "s1"})))
        capsys.readouterr()
        assert team_stop.main() == 0
        return capsys.readouterr().out

    assert stop() == ""  # nothing keeps this seat going
    assert both(watchers) == ({"t"}, set())
    assert b(run, "add", "work", "--class", "build", *ORCH) == 0
    assert b(run, "take", "T1", "--seat", "agent2") == 0
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent2") == 0
    both(watchers)  # what those three said
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "2 open review threads")
    assert "open review threads" in stop()  # kept going: the seat is nudged for ending its turn all the same
    assert both(watchers) == ({"t"}, set())


def test_a_comment_nudges_minder_and_pr_queue(tmp_path, pg_dsn, monkeypatch):
    """A comment can be the run's first word (board.orchestrator_started): both of them hear of it."""
    monkeypatch.setenv("BOARD_LIVE", "0")
    prun = tmp_path / "prun"
    store.new_run(prun, pg_dsn, "mac", "prun", tmp_path / "mac.lock").write_roster(ROSTER)
    assert b(prun, "add", "work", "--seat", "user") == 0
    opened = {name: wake.open_fifo(prun, name) for name in ("minder", "pr_queue")}
    try:
        board.add_comment(prun, "user", "T1", "start with this one")
        assert [wake.wait(opened[name][0], 0) for name in ("minder", "pr_queue")] == [{"b"}, {"p"}]
    finally:
        for rfd, wfd in opened.values():
            wake.close_fifo(rfd, wfd)
