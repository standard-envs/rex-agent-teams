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
        return "Signed in with API key" in screen
    return True


def inspect(seat, cli):
    try:
        marker = json.loads(Path("/tmp/started-" + seat).read_text())
        if marker["cli"] != cli or type(marker["pid"]) is not int:
            return False
        proc = Path("/proc") / str(marker["pid"])
        process = (proc / "comm").read_text().strip()
        if (proc / "stat").read_text().split(") ", 1)[1].startswith("Z"):
            return False
        screen = ""
        if cli in {"agy", "cursor-agent"}:
            screen = subprocess.check_output(
                ["rex", "capture", "-b", seat, "--trim"],
                timeout=2,
                stderr=subprocess.DEVNULL,
            ).decode(errors="replace")
        return ready(cli, process, screen)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        subprocess.SubprocessError,
    ):
        return False


if __name__ == "__main__":
    expected = json.loads(sys.argv[1])
    until = time.monotonic() + 25
    while True:
        missing = [name for name, cli in expected.items() if not inspect(name, cli)]
        if not missing or time.monotonic() >= until:
            print(json.dumps(missing))
            break
        time.sleep(1)
