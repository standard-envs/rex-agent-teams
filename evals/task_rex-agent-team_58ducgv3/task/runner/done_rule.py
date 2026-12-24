"""Check the task's own stop rule each time the team's board or an inbox changes. Runs in the lane."""

import ctypes
import os
import select
import subprocess
import sys
from pathlib import Path

CHANGES = 8 | 64 | 128 | 256 | 512  # written, moved out, moved in, created, deleted


def main(team, rule):
    """Print "done" once the rule exits 0. End quietly when the host closes stdin."""
    state = Path(os.getenv("AGENT_TEAM_STATE") or Path.home() / ".local/state/rex-agent-team")
    run = Path.home() / "runs/probe"
    env = {**os.environ, "RUN": str(run), "TEAM": team, "PGHOST": "/tmp", "PGPORT": "5433",
           "PGDATABASE": "rex_agent_team", "PGOPTIONS": "-c default_transaction_read_only=on"}
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    while True:
        # A folder that is not there yet is reached through its nearest parent. Watching one twice
        # is harmless, and the check comes after, so a change in between is never missed.
        for folder in (state / team, run / "inbox", *(run / "inbox").glob("*/")):
            while not folder.is_dir():
                folder = folder.parent
            if libc.inotify_add_watch(fd, os.fsencode(folder), CHANGES) < 0:
                raise OSError(ctypes.get_errno(), "watching the team's state")
        try:
            if not subprocess.run(["bash", "-c", rule], env=env, stdin=subprocess.DEVNULL, timeout=60,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                print("done", flush=True)
                return
        except subprocess.TimeoutExpired:
            pass  # The next change asks again.
        ready, _, _ = select.select([fd, sys.stdin], [], [])
        if sys.stdin in ready:
            return
        os.read(fd, 65536)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
