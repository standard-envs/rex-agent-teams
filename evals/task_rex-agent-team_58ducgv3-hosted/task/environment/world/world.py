#!/usr/bin/env python3
"""Start the recorded world inside the task's own container, then say it is ready.

It runs the same service start-up and database restore as the local launcher, here rather than from outside.
Harbor's health check waits for READY, so no agent starts before the repository, board and app are up."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/opt/world")
os.environ["REX_REHEARSAL_TIMEOUT_SECONDS"] = "600"
import application

RUN = Path("/run/world")
READY, DONE = RUN / "ready", RUN / "done"
SEED = Path("/opt/world/environment/initial_state")
BOARD = Path("/var/lib/team-hub/board.sqlite")
WORKERS = [f"agent{n}" for n in range(1, 11)]
# What the services image sets for itself. The agents share this container, so it stays out of theirs.
SERVICES = {
    "HOME": "/tmp", "PYTHONPATH": "/app/src", "GITHUB_EMULATOR_DATA_DIR": "/tmp/ghdata",
    "GITHUB_EMULATOR_DATABASE_URL": "sqlite+aiosqlite:////tmp/ghdata/github_emulator.db",
    "GITHUB_EMULATOR_BASE_URL": "https://forge.test", "GITHUB_EMULATOR_HOSTNAME": "forge.test",
    "TRIAL_MEMBERS": json.dumps(["orchestrator", *WORKERS]),
}


def as_user(user, *args, **options):
    return ["runuser", "-u", user, "--", *args], {"env": {**os.environ, **SERVICES}, **options}


def execute(service, *args, data=None, user="postgres", timeout=None):
    command, options = as_user(user, *args, input=data, timeout=timeout)
    return subprocess.check_output(command, **options)


def extract(service, revision, repo, destination, directory="/candidate"):
    archive = execute(service, "git", "-C", f"/tmp/ghdata/repos/admin/{repo}.git", "archive", revision)
    execute(service, "tar", "xf", "-", "--no-same-owner", "-C", directory, data=archive, user="nobody")


application.execute, application.extract = execute, extract


def checkout(repo):
    """Give the agents' user a signed-in clone, and the system the forge's certificate.

    The clone sits below the working folder: installers that run there would follow the repository's own settings."""
    shutil.copy("/tmp/lab.crt", "/usr/local/share/ca-certificates/forge.crt")
    subprocess.run(["update-ca-certificates"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["runuser", "-l", "agent", "-c", f"""set -e
umask 077; mkdir -p ~/.config/gh; printf 'forge.test:\n    oauth_token: %s\n    user: admin\n    git_protocol: https\n' "$(cat)" >~/.config/gh/hosts.yml
git config --global credential.https://forge.test.helper '!gh auth git-credential'
git config --global user.name 'Local replay'; git config --global user.email lane@example.test
git clone --quiet https://forge.test/admin/{repo}.git /workspace/repo"""],
        input=Path("/tmp/gym-token").read_bytes(), check=True)


def received():
    """The workers whose pong the orchestrator has read from its inbox."""
    with sqlite3.connect(f"file:{BOARD}?mode=ro", uri=True) as board:
        read, = board.execute("SELECT inbox_cursor FROM agents WHERE name='orchestrator'").fetchone() or (0,)
        return {sender for sender, text in board.execute(
            "SELECT sender, text FROM messages WHERE n<=? AND instr(','||recipients||',', ',orchestrator,')", (read,))
            if text.strip().lower().startswith("pong")}


def main():
    RUN.mkdir(exist_ok=True)
    with open("/etc/hosts", "a") as hosts:
        hosts.write("127.0.0.1 forge.test\n")
    command, options = as_user("postgres", "python", "/lab/start.py")
    services = subprocess.Popen(command, **options)
    while not Path("/tmp/ready").exists():
        if services.poll() is not None:
            raise SystemExit("The services stopped before they were ready")
        time.sleep(1)
    state = json.loads((SEED / "initial-state.json").read_text())
    repo = json.loads((SEED / "manifest.json").read_text())["work_repo"].split("/")[-1]
    application.launch("world", state["base_sha"], repo)
    application.wait_for_api("world")
    subprocess.Popen(["runuser", "-u", "agent", "--", "python", "/opt/world/tracker.py"])
    checkout(repo)
    READY.touch()
    print("The world is ready", flush=True)
    while not DONE.exists():
        time.sleep(1)
        try:
            if received() >= set(WORKERS):
                DONE.touch()
        except sqlite3.Error:
            continue  # No board yet, or it is being written.
    services.wait()


if __name__ == "__main__":
    main()
