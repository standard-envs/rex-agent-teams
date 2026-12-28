"""Wait for native board commits in the isolated Linux lane. Emit hints, never evidence."""

import ctypes
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import time


# The lane image installs a second copy, and a login shell finds that one first.
LANE_DONE = (
    Path("/opt/plugin/docker-sandbox-environments/bin/lane-done"),
    Path("/home/agent/.local/bin/lane-done"),
)


def board_writes(lock):
    """Watch the nearest existing parent before launch, then the team's board.lock."""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    # board.py opens the lock in append mode. Linux reports IN_CLOSE_WRITE
    # when that writable descriptor closes even if the lock stays empty.
    close_write, moved_to, created, overflow, ignored = 8, 128, 256, 16384, 32768
    try:
        # Bash closes the script after its final statement. Earlier opens (e.g.
        # reading help) can also wake us, so the host always verifies the note.
        signoffs = {
            libc.inotify_add_watch(fd, os.fsencode(command), 16)  # IN_CLOSE_NOWRITE
            for command in LANE_DONE
        } - {-1}
        if not signoffs:
            raise OSError(ctypes.get_errno(), "watching lane-done")
        parent = lock.parent
        while not parent.is_dir():
            parent = parent.parent
        armed = False
        while True:
            watch = libc.inotify_add_watch(
                fd, os.fsencode(parent), close_write | moved_to | created
            )
            if watch < 0:
                raise OSError(ctypes.get_errno(), "watching native board")
            if not armed:
                print("ready", flush=True)
                armed = True
            if parent != lock.parent:
                child = parent / lock.relative_to(parent).parts[0]
                if child.is_dir():
                    parent = child
                    continue
            else:
                # A directory and its first lock write can arrive in one batch.
                if lock.exists():
                    yield "board"
            while True:
                ready, _, _ = select.select([fd, sys.stdin], [], [])
                if sys.stdin in ready:
                    return
                data = os.read(fd, 65536)
                offset = 0
                changed = finished = False
                while offset < len(data):
                    wd, mask, _, size = struct.unpack_from("iIII", data, offset)
                    offset += 16
                    name = os.fsdecode(data[offset : offset + size].rstrip(b"\0"))
                    offset += size
                    if mask & overflow or (wd in (watch, *signoffs) and mask & ignored):
                        raise RuntimeError("Native board watch interrupted")
                    if wd in signoffs:
                        finished = True
                    if wd == watch and name == lock.name and mask & close_write:
                        changed = True
                # The host stops reading on verified sign-off. Drain registrations
                # first, including a lock created before we attached to its directory.
                if (parent == lock.parent and changed) or (finished and lock.exists()):
                    yield "board"
                if finished:
                    yield "finish"
                if parent != lock.parent and child.is_dir():
                    parent = child
                    break
    finally:
        os.close(fd)


def read_cursor(command, budget=None):
    """Let supervisor EOF interrupt even a blocked database read in this lane."""
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as query:
        deadline = time.monotonic() + budget if budget is not None else None
        def remaining():
            return max(0, deadline - time.monotonic()) if deadline is not None else None

        result = bytearray()
        try:
            while True:
                ready, _, _ = select.select([sys.stdin, query.stdout], [], [], remaining())
                if not ready:
                    raise subprocess.TimeoutExpired(command, budget)
                if sys.stdin in ready:
                    return None
                chunk = os.read(query.stdout.fileno(), 4096)
                if not chunk:
                    break
                result.extend(chunk)
            if query.wait(timeout=remaining()):
                raise subprocess.CalledProcessError(query.returncode, command)
            return int(result)
        finally:
            if query.poll() is None:
                query.kill()


def main(team, budget):
    """Read only the registration cursor. Require independent sign-off verification on the host."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", team):
        raise ValueError("Invalid lineup")
    state = Path(
        os.getenv("AGENT_TEAM_STATE") or Path.home() / ".local/state/rex-agent-team"
    )
    ended = Path.home() / "runs/probe/ended"
    last = 0
    for event in board_writes(state / team / "board.lock"):
        if event == "finish":
            if ended.exists():
                print("finish", flush=True)
            continue
        try:
            cursor = read_cursor(
                [
                    "psql",
                    "-XAt",
                    "-h",
                    "/tmp",
                    "-p",
                    "5433",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "rex_agent_team",
                    "-c",
                    f"select count(*) from events where team='{team}' and run_id='probe' "
                    "and body->>'op'='note' and body ? 'worktree'",
                ], budget=budget,
            )
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            # A registration read is auxiliary. Keep draining the independent
            # finish event and let the supervisor verify the SQL sign-off.
            print("missed", flush=True)
            continue
        if cursor is None:
            return
        if cursor > last:
            # Count matching append-only notes, not sequence IDs shared with
            # unrelated events. A single Git read cannot recover past states.
            for _ in range(last + 1, cursor):
                print("missed", flush=True)
            last = cursor
            print("registration", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]))
