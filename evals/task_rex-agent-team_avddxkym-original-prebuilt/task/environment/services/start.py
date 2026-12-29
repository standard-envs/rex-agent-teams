"""Restore one trial's shared services from a read-only opening. Never run agent code here."""

import base64
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time

from prior_job import restore, validate_job
from refresh import refresh

SEED = Path("/seed")
LAB = Path("/lab")
HISTORY = Path("/opt/history")
STORE = Path("/tmp/ghdata")
PG = Path("/tmp/database")
READY = Path("/tmp/ready")


def run(*cmd, **kwargs):
    """Run a provisioning command and stop at the first failed dependency."""
    return subprocess.run(cmd, check=True, **kwargs)


def tracker(board, opening):
    """Expose attachments through the same MCP endpoint as their issues."""
    rows = []
    attachment = opening.get("attachment")
    if attachment:
        issue = next(i for i in board["issues"] if i["key"] == attachment["issue"])
        name = attachment["bytes_file"]
        if Path(name).name != name or not name.endswith(".bundle"):
            raise ValueError("Invalid attachment path")
        rows.append(
            dict(
                id=attachment["id"],
                title=attachment["filename"],
                issueId=issue["id"],
                base64Content=base64.b64encode((SEED / name).read_bytes()).decode(),
            )
        )
    Path("/tmp/attachments.json").write_text(json.dumps(rows))
    Path("/tmp/board.json").symlink_to(SEED / "board.json")


def import_forge(board, opening, repo, auth):
    """Create the repo via Fullsend, then restore Git objects and exact PR numbers."""

    def api(path, *fields):
        output = subprocess.check_output(["gh", "api", path, *fields], env=auth)
        return json.loads(output)

    base = opening["base_ref"]
    slug = api("user/repos", "-f", "name=" + repo, "-F", "auto_init=false")["full_name"]
    (disk,) = STORE.rglob(repo + ".git")

    def git(*args, **kwargs):
        run("git", "-C", disk, *args, **kwargs)

    with (SEED / "history.pack").open("rb") as pack:
        git("index-pack", "--stdin", stdin=pack, stdout=subprocess.DEVNULL)
    # The image holds every earlier commit, so the forge serves the whole history.
    for part in HISTORY.iterdir():
        shutil.copyfile(part, disk / "objects/pack" / part.name)
    git("symbolic-ref", "HEAD", "refs/heads/" + base)

    def restore_branch(name, sha):
        # A direct git update-ref leaves Fullsend's branches table empty until
        # the first push. Protection and branch discovery must work at startup.
        ref = "refs/heads/" + name
        created = api(f"repos/{slug}/git/refs", "-f", "ref=" + ref, "-f", "sha=" + sha)
        if created["ref"] != ref or created["object"]["sha"] != sha:
            raise RuntimeError("Forge restored the wrong branch")

    restore_branch(base, opening["base_sha"])
    issues = {i["key"]: i["title"] for i in board["issues"]}
    for pr in opening["open_pulls"]:
        restore_branch(pr["head"], pr["sha"])
        with sqlite3.connect(STORE / "github_emulator.db") as db:
            if (
                db.execute(
                    "UPDATE repositories SET next_issue_number=? WHERE name=?",
                    (pr["number"], repo),
                ).rowcount
                != 1
            ):
                raise RuntimeError("Cannot restore PR number")
        key = pr["issue"]
        created = api(
            f"repos/{slug}/pulls",
            "-f",
            "title=" + (pr.get("title") or f"{key}: {issues[key]}"),
            "-f",
            "head=" + pr["head"],
            "-f",
            "base=" + base,
        )
        if (created["number"], created["head"]["sha"], created["base"]["sha"]) != (
            pr["number"],
            pr["sha"],
            opening["base_sha"],
        ):
            raise ValueError("Forge returned different opening refs")
    git("fsck", "--connectivity-only", "--no-dangling")
    if opening["open_pulls"]:
        refresh(STORE)
    hook = disk / "hooks/post-receive"
    if hook.exists():
        raise RuntimeError("Unexpected receive hook")
    shutil.copyfile(LAB / "record-push.py", hook)
    hook.chmod(0o700)
    Path("/tmp/forge-updates.jsonl").touch()
    if (SEED / "prior-job.json").exists():
        prior = json.loads((SEED / "prior-job.json").read_text())
        validate_job(prior, opening["base_sha"])
        restore(prior, repo)


def serve(children):
    """Supervise localhost services, publishing readiness only after the import."""
    os.umask(0o077)
    opening = json.loads((SEED / "initial-state.json").read_text())
    board = json.loads((SEED / "board.json").read_text())
    repo = json.loads((SEED / "manifest.json").read_text())["work_repo"].split("/")[-1]
    tracker(board, opening)
    token = secrets.token_hex(24)
    Path("/tmp/gym-token").write_text(token)
    run(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-subj",
        "/CN=forge.test",
        "-addext",
        "subjectAltName=DNS:forge.test,IP:127.0.0.1",
        "-days",
        "1",
        "-keyout",
        "/tmp/lab.key",
        "-out",
        "/tmp/lab.crt",
        stderr=subprocess.DEVNULL,
    )
    password = Path("/tmp/pg-secret")
    password.write_text(secrets.token_hex(24))
    run(
        "initdb",
        "-D",
        PG,
        "--auth-host=scram-sha-256",
        "--auth-local=trust",
        "--pwfile=" + str(password),
        stdout=subprocess.DEVNULL,
    )
    children["postgres"] = subprocess.Popen(
        ["postgres", "-D", PG, "-h", "127.0.0.1", "-k", PG, "-c", "wal_level=logical"]
    )
    children["temporal"] = subprocess.Popen(
        ["temporal", "server", "start-dev", "--ip", "127.0.0.1", "--headless"]
    )
    children["tracker"] = subprocess.Popen(["node", LAB / "linear.mjs"])
    children["forge"] = subprocess.Popen(
        [sys.executable, LAB / "run_logs.py"],
        env=dict(os.environ, GITHUB_EMULATOR_DEFAULT_ADMIN_TOKEN=token),
    )
    for port in (5432, 7233, 3337, 443):
        while True:
            check(children)
            try:
                with socket.create_connection(("127.0.0.1", port)):
                    break
            except ConnectionRefusedError:
                time.sleep(0.2)
    run("psql", "-h", PG, "-v", "ON_ERROR_STOP=1", "-c", "CREATE EXTENSION vector")
    import_forge(
        board,
        opening,
        repo,
        dict(
            os.environ,
            GH_HOST="forge.test",
            GH_ENTERPRISE_TOKEN=token,
            SSL_CERT_FILE="/tmp/lab.crt",
            GH_NO_UPDATE_NOTIFIER="1",
        ),
    )
    check(children)
    run("temporal", "operator", "cluster", "health")
    children["push-marker"] = subprocess.Popen([sys.executable, LAB / "push_marker.py"])
    READY.touch()
    while True:
        check(children)
        time.sleep(1)


def check(children):
    for name, process in children.items():
        if process.poll() is not None:
            raise RuntimeError(f"{name} stopped with status {process.returncode}")


if __name__ == "__main__":
    children = {}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        serve(children)
    finally:
        READY.unlink(missing_ok=True)
        for process in children.values():
            process.terminate()
        for process in children.values():
            process.wait()
