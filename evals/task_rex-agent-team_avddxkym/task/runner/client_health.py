"""Check the actual native clients inside the lane. Never export terminal contents."""

import json
from pathlib import Path
import subprocess
import sys
import time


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


def diagnose(seat, cli, *, until=None):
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
            # Share the existing lineup deadline. A hung terminal must not
            # outlive the entire sweep or hide which capture stalled.
            remaining = None if until is None else until - time.monotonic()
            if remaining is not None and remaining <= 0:
                return "capture deadline reached"
            screen = subprocess.check_output(
                ["rex", "capture", "-b", seat, "--trim"],
                stderr=subprocess.DEVNULL, timeout=remaining,
            ).decode(errors="replace")
        except (OSError, subprocess.SubprocessError):
            return "terminal unavailable"
    return status(cli, process, screen)


if __name__ == "__main__":
    expected = json.loads(sys.argv[1])
    until = time.monotonic() + 25
    # A previously ready client can exit or lose its login during another seat's startup.
    # Report success only when the entire lineup is ready in a single sweep.
    while True:
        issues = {}
        for name, cli in expected.items():
            reason = diagnose(name, cli, until=until)
            if reason:
                issues[name] = reason
        if not issues or time.monotonic() >= until:
            break
        time.sleep(1)
    print(json.dumps(issues))
