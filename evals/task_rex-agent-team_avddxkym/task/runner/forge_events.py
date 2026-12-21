"""Wait inside Fullsend for an SQLite write or the native post-receive journal."""

import ctypes
import os
import select
import struct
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


if __name__ == "__main__":
    import subprocess

    for _ in changes():
        subprocess.run(
            [sys.executable, "-I", "-c", sys.argv[2], sys.argv[1]], check=True
        )
