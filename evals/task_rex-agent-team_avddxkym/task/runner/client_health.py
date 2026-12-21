"""Check the actual native clients inside the lane. Never export terminal contents."""

import ctypes
import json
import os
import select
from pathlib import Path
import subprocess
import sys


def ready(cli, process, screen):
    # Pi renames its Node process to pi at startup. Wait for that transition.
    if process != cli:
        return False
    if cli == "agy":
        return "Gemini API key" in screen and "Select login method" not in screen
    if cli == "cursor-agent":
        return screen.rfind("Signed in with API key") > screen.rfind("auth_unavailable: no auth available")
    return True


def status(cli, process, screen):
    """Return a safe diagnosis. Screen text never leaves the lane."""
    if process != cli:
        return "waiting for client"
    if ready(cli, process, screen):
        return None
    if cli == "cursor-agent" and "auth_unavailable: no auth available" in screen:
        return "login required"
    if cli == "cursor-agent" or (cli == "agy" and "Select login method" not in screen):
        return "waiting for client"
    return "login required"


def diagnose(seat, cli):
    """Keep the process state separate from a failed Rex capture."""
    try:
        marker = json.loads(Path("/tmp/started-" + seat).read_text())
    except (OSError, ValueError):
        return "waiting for launcher"
    if (
        not isinstance(marker, dict)
        or marker.get("cli") != cli
        or type(marker.get("pid")) is not int
        or marker["pid"] <= 0
    ):
        return "invalid launch marker"
    try:
        proc = Path("/proc") / str(marker["pid"])
        process = (proc / "comm").read_text().strip()
        if (proc / "stat").read_text().rsplit(") ", 1)[1].startswith("Z"):
            return "client exited"
    except (FileNotFoundError, ProcessLookupError):
        return "client exited"
    except (OSError, IndexError):
        return "process unavailable"
    screen = ""
    if process == cli and cli in {"agy", "cursor-agent"}:
        try:
            # Rex bounds each individual capture. Harbor owns the setup deadline.
            screen = subprocess.check_output(
                ["rex", "capture", "-b", seat, "--trim"],
                stderr=subprocess.DEVNULL,
            ).decode(errors="replace")
        except (OSError, subprocess.SubprocessError):
            return "terminal unavailable"
    return status(cli, process, screen)


def pane_changes():
    """Arm before the first sweep. Only observe write notifications, never tty data."""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    try:
        # Each Rex client writes through its PTY slave. The interactive shell
        # stays alive and writes a new prompt even when the client exits silently.
        # Watch the devices individually after lane launch creates the panes.
        for pane in Path("/dev/pts").glob("[0-9]*"):
            if libc.inotify_add_watch(fd, os.fsencode(pane), 2) < 0:  # IN_MODIFY
                raise OSError(ctypes.get_errno(), "watching Rex pane")
        yield
        while True:
            readable, _, _ = select.select([fd, sys.stdin], [], [])
            if sys.stdin in readable:  # Host cancelled setup or disconnected.
                return
            os.read(fd, 65536)
            yield
    finally:
        os.close(fd)


def readiness(expected, changes):
    """Report transitions only. All clients must pass in the same sweep."""
    previous = None
    for _ in changes:
        issues = {}
        for seat, cli in expected.items():
            reason = diagnose(seat, cli)
            if reason:
                issues[seat] = reason
        if issues != previous:
            yield issues
            previous = issues
        if not issues or "client exited" in issues.values():
            return


if __name__ == "__main__":
    for issues in readiness(json.loads(sys.argv[1]), pane_changes()):
        print(json.dumps(issues), flush=True)
