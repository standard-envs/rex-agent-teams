"""wake: tell a watcher that sleeps (minder.py, hooks/pr_queue.py) that something changed, over a named
pipe at <run>/locks/<name>.wake.

A writer calls `nudge`; the watcher holds `open_fifo` and sleeps in `wait`, which returns the reasons
sent (one letter each) as soon as one arrives, and an empty set when its time is up. The watcher reads
the record itself on each wake, so a nudge carries no data, and one sent while nobody listens is
dropped: it never blocks or fails the writer. inbox.py imports this and its hooks may run under
macOS's /usr/bin/python3 (3.9), so nothing newer than 3.9 outside annotations.
"""

from __future__ import annotations

import contextlib
import os
import select
import stat
from pathlib import Path
from typing import Any

# board ops after which the minder has something to look at again: seats, tickets, holds, the run start
BOARD_WAKE_OPS = frozenset(
    {"add", "take", "put", "done", "drop", "block", "reopen", "reassign", "hold", "release", "ruling", "started", "mistake"}
)
# board ops after which the PR queue has something to look at again
PR_WAKE_OPS = frozenset({"put", "done", "ready", "reopen", "block", "started"})
# board ops whose words, when the orchestrator wrote them, go in the ticket's Slack thread
SLACK_OPS = frozenset({"note", "block", "reopen", "done"})


def fifo_path(run: Path, name: str) -> Path:
    return run / "locks" / f"{name}.wake"


def open_fifo(run: Path, name: str) -> tuple[int, int]:
    """The watcher's ends of its FIFO, made when it is not there: (read, dummy write). The write end
    stays open so that a writer closing never ends the read side's input (an end of file wakes `select`
    for good)."""
    path = fifo_path(run, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        if not stat.S_ISFIFO(path.lstat().st_mode):  # something else left at that name
            path.unlink()
    with contextlib.suppress(FileExistsError):
        os.mkfifo(path, 0o600)
    rfd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        wfd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        os.close(rfd)
        raise
    return rfd, wfd


def close_fifo(rfd: int, wfd: int) -> None:
    for fd in (rfd, wfd):
        with contextlib.suppress(OSError):
            os.close(fd)


def drain(rfd: int) -> set[str]:
    """Every reason sent since the last read."""
    got = b""
    while True:
        try:
            chunk = os.read(rfd, 4096)
        except BlockingIOError:
            break
        if not chunk:
            break
        got += chunk
    return set(got.decode("ascii", "ignore"))


def wait(rfd: int, timeout: float) -> set[str]:
    """Sleep until a nudge arrives or `timeout` seconds pass; the reasons sent, or an empty set."""
    ready, _, _ = select.select([rfd], [], [], max(0.0, timeout))
    return drain(rfd) if ready else set()


def nudge(run: Path, name: str, reason: bytes = b"1") -> None:
    """Send one reason letter to watcher `name`. With no FIFO, no watcher, or a full pipe, nothing happens."""
    with contextlib.suppress(OSError):
        fd = os.open(fifo_path(run, name), os.O_WRONLY | os.O_NONBLOCK)
        try:
            os.write(fd, reason)
        finally:
            os.close(fd)


def nudge_events(run: Path, events: list[dict[str, Any]]) -> None:
    """Nudge the watchers that the board events just appended concern."""
    ops = {e.get("op") for e in events}
    if ops & BOARD_WAKE_OPS:
        nudge(run, "minder", b"b")
    if ops & PR_WAKE_OPS or any(e.get("op") == "note" and e.get("pr") for e in events):
        nudge(run, "pr_queue", b"p")
    if "block" in ops:
        nudge(run, "slack", b"q")
    if any(e.get("by") == "orchestrator" and e.get("op") in SLACK_OPS for e in events):
        nudge(run, "slack", b"w")
