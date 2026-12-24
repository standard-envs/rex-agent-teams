"""Wait inside Fullsend for an SQLite write or the native post-receive journal."""

import ctypes
import os
import select
import struct
import signal
import subprocess
import sys


def changes():
    """Arm before the initial snapshot. Drain bursts and ignore the reader's own opens."""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    try:
        modify, close_write, moved_to, overflow, ignored = 2, 8, 128, 16384, 32768
        # Linux directory watches report named modifications of child files,
        # including in-place SQLite database and WAL writes across reopenings.
        database = libc.inotify_add_watch(fd, b"/tmp/ghdata", modify | moved_to)
        journal = libc.inotify_add_watch(fd, b"/tmp", close_write | moved_to)
        if min(database, journal) < 0:
            raise OSError(ctypes.get_errno(), "watching forge")
        yield
        while True:
            signals = select.select([fd, sys.stdin], [], [])[0]
            if sys.stdin in signals:
                # EOF and the last write can arrive together. Sample once
                # more before closing, even if the notification is queued.
                yield
                return
            data = os.read(fd, 65536)
            pos = 0
            # Journal writes are wakeups. A revision is eligible only when the
            # peer actually saw matching live Git and API heads (probes.pending).
            changed = False
            while pos < len(data):
                wd, mask, _, length = struct.unpack_from("iIII", data, pos)
                pos += 16
                name = data[pos : pos + length].rstrip(b"\0")
                pos += length
                if mask & (overflow | ignored):
                    raise RuntimeError("Forge observation interrupted")
                if (
                    wd == database
                    and name in {b"github_emulator.db", b"github_emulator.db-wal"}
                ) or (wd == journal and name == b"forge-updates.jsonl"):
                    changed = True
            if changed:
                yield
    finally:
        os.close(fd)


def snapshot(repo, query, budget):
    """Bound each local read by Harbor's collection allowance, including its Git child."""
    with subprocess.Popen(
        [sys.executable, "-I", "-c", query, repo],
        stdin=subprocess.DEVNULL, start_new_session=True,
    ) as child:
        try:
            status = child.wait(timeout=budget)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        if status:
            raise subprocess.CalledProcessError(status, child.args)


if __name__ == "__main__":
    for _ in changes():
        snapshot(sys.argv[1], sys.argv[2], float(sys.argv[3]))
