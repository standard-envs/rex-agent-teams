"""Snapshot the service-owned state before launch and again before hub collection."""

import hashlib
import io
import os
import sys
import tarfile
import tempfile
import json
import re
import shutil
import subprocess
from pathlib import Path

# Only these application records belong to the task. Exclude forge users,
# tokens, tracker credentials, runner configuration and provider traffic.
# Keep status transitions in the isolated tracker itself. A later edit or reopen
# must not move the time of first closure. Timestamps use the service clock.
TRACKER_HISTORY = """
CREATE TABLE rex_transitions (
  seq INTEGER PRIMARY KEY, issue_id TEXT NOT NULL, state_id TEXT, at REAL NOT NULL
);
CREATE TRIGGER rex_state_change AFTER UPDATE OF state_id ON issues
WHEN NEW.state_id IS NOT OLD.state_id
BEGIN
  INSERT INTO rex_transitions(issue_id, state_id, at)
    VALUES (NEW.id, NEW.state_id, (julianday('now') - 2440587.5) * 86400.0);
END;
"""

TABLES = """
import json, sqlite3, sys
db = sqlite3.connect('file:' + sys.argv[1] + '?mode=ro', uri=True)
db.row_factory = sqlite3.Row
db.execute("BEGIN")
rows = {name: [dict(r) for r in db.execute("SELECT * FROM " + name)]
        for name in sys.argv[2:]}
print(json.dumps(rows, sort_keys=True))
"""


def edits(repo):
    """Diff the working tree against HEAD, including new files via a private index."""
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        git = ["git", "-C", str(repo), "-c", "core.fsmonitor=false"]
        subprocess.run([*git, "read-tree", "HEAD"], env=env, check=True)
        paths = [".", ":(exclude,glob)**/.env", ":(exclude,glob)**/.env.*"]
        subprocess.run([*git, "add", "-N", "--", *paths], env=env, check=True)
        return subprocess.check_output(
            [
                *git,
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                # Keep added bytes visible to the host filter, including NULs.
                "--text",
                "HEAD",
                "--",
                *paths,
            ],
            env=env,
        )


def write_edits():
    """Run inside the lane. Only fixed member names leave the workspace."""
    listing = subprocess.check_output(
        ["git", "-C", "/workspace", "worktree", "list", "--porcelain", "-z"]
    )
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as out:
        for index, record in enumerate(listing.split(b"\0\0")):
            if not record:
                continue
            fields = dict(item.partition(b" ")[::2] for item in record.split(b"\0"))
            if b"prunable" in fields or b"bare" in fields:
                continue
            patch = edits(os.fsdecode(fields[b"worktree"]))
            for suffix, data in (
                ("patch", patch),
                ("ref", fields[b"HEAD"] + b" " + fields.get(b"branch", b"detached")),
            ):
                member = tarfile.TarInfo(f"{index}.{suffix}")
                member.size = len(data)
                out.addfile(member, io.BytesIO(data))


if __name__ == "__main__":
    write_edits()


def safe_edits(source, output, tokens):
    """Rebuild the lane tar on the host without persisting literal Hub tokens."""
    secrets = [token.encode() for token in tokens if token]
    with (
        tarfile.open(fileobj=source, mode="r|") as incoming,
        tarfile.open(output, mode="x") as outgoing,
    ):
        for member in incoming:
            if not member.isfile() or not re.fullmatch(
                r"[0-9]+[.](patch|ref)", member.name
            ):
                raise ValueError("Unexpected lane edit")
            with incoming.extractfile(member) as stream:
                data = stream.read()
            for secret in secrets:
                data = data.replace(secret, b"[redacted]")
            clean = tarfile.TarInfo(member.name)
            clean.size = len(data)
            outgoing.addfile(clean, io.BytesIO(data))


# Run as the lane user. Never copy arguments, credentials or the contents of scratch.
# This participant-writable file is a board observation. The verifier separately
# requires the lead action, SQL end note and supervisor acknowledgement.
# board.now() writes an ISO timestamp with second precision and one newline.
# Both collection modes use the same descriptor for inspection and reading.
END_MARKER = r"""
import errno, os, re, stat
def end_marker(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return ""
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENXIO):
            return ""
        raise
    try:
        info = os.fstat(fd)
        largest = len(b"2000-01-01T00:00:00+00:00\n")
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= largest:
            return ""
        raw = os.read(fd, largest + 1)
        if not re.fullmatch(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|\+00:00)\n?", raw):
            return ""
        return raw.decode("ascii").strip()
    finally:
        os.close(fd)
"""

LAUNCH_MARKER = r"""
import json, os, stat
def launched_client(path, pid, comm):
    "Use the launcher PID and process title even if Node has overwritten argv."
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return False
            # configure.py writes this exact compact launch record before exec.
            expected = json.dumps(dict(cli=comm, pid=pid)).encode()
            return stream.read(len(expected) + 1) == expected
    except OSError:
        return False
"""

RESOURCES = END_MARKER + LAUNCH_MARKER + r"""
import json, os, re, subprocess, sys, tomllib
from pathlib import Path
home = Path.home()
run = home / "runs/probe"
config = run / "team.toml"
if not config.is_file() and sys.argv[1] == "initial":
    for fallback in (
        Path("/opt/lane/plugin/templates/team-run/team.toml"),
        Path("/opt/plugin/templates/team-run/team.toml"),
    ):
        if fallback.is_file():
            config = fallback
            break
team = tomllib.loads(config.read_text()) if config.is_file() else {}
def supervised(argv):
    "Recognize the lane clients and hooks that stay alive through collection."
    if not argv:
        return False
    exe = Path(os.fsdecode(argv[0]))
    if argv in ([b"python3", b"/opt/plugin/scripts/inbox.py", b"wait"],
                [b"python3", b"/opt/lane/plugin/scripts/inbox.py", b"wait"],
                [b"/bin/sh", b"-c", b'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/inbox.py" wait']):
        return True
    if exe.name == "codex-code-mode-host" and exe.is_relative_to(home / ".codex"):
        return True
    if exe.name == "node":
        return exe.is_relative_to(home / ".gym-grok")
    if argv[3:4] == [b"grok-agent-host-supervisor"] and argv[:2] == [b"/bin/sh", b"-c"]:
        return True
    return argv[1:2] in ([b"/opt/plugin/scripts/board_server.py"],
                         [b"/opt/lane/plugin/scripts/board_server.py"])


jobs, sockets = [], set()
for proc in Path("/proc").glob("[0-9]*"):
    try:
        if proc.name == str(os.getpid()) or proc.stat().st_uid != os.getuid():
            continue
        argv = (proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
        if supervised(argv):
            continue
        seat = next((os.fsdecode(v.split(b"=", 1)[1]) for v in (proc / "environ").read_bytes().split(b"\0")
                     if v.startswith(b"TEAM_SEAT=")), "")
        if re.fullmatch(r"[A-Za-z0-9_-]+", seat) and launched_client(
                Path("/tmp") / ("started-" + seat), int(proc.name), (proc / "comm").read_text(errors="replace").strip()):
            continue
        # Listeners can outlive the checkout or run in /tmp. The opening
        # inventory accounts for inherited services, including the ledger.
        for fd in (proc / "fd").iterdir():
            try:
                target = os.readlink(fd)
            except FileNotFoundError:
                continue
            if target.startswith("socket:["):
                sockets.add(target[8:-1])
        cwd = (proc / "cwd").readlink()
        if (".worktrees" in cwd.parts or
                cwd.is_relative_to(home / ".cache") and any(re.fullmatch("[A-Z]+-[0-9]+", p) for p in cwd.parts)
                or seat):
            jobs.append(proc.name + " " + (proc / "comm").read_text(errors="replace").strip())
    except (FileNotFoundError, PermissionError, ProcessLookupError):
        continue
ports = []
for table in ("tcp", "tcp6"):
    path = Path("/proc/net") / table
    if path.exists():
        for line in path.read_text().splitlines()[1:]:
            fields = line.split()
            if fields[3]=="0A" and fields[9] in sockets:
                ports.append(int(fields[1].split(":")[1],16))
ended = run / "ended"
marker = end_marker(ended)
head = subprocess.check_output(["git","-C","/workspace","rev-parse","HEAD"],text=True).strip()
print(json.dumps(dict(merge_by=team.get("merge_by"),head=head,board_ended=marker,
    scratch=sorted(p.name for p in (home/".cache").glob("*") if re.fullmatch("[A-Z]+-[0-9]+",p.name)),
    jobs=sorted(jobs), ports=sorted(set(ports)))))
"""

# Save the actual installed migration log and job IDs from the isolated forge.
GATE = """
import hashlib, json
from pathlib import Path
p=Path("/seed/prior-job.json")
if p.exists():
    prior=json.loads(p.read_bytes())
    job=prior["job"]["id"]
    log=Path("/tmp/ghdata/logs/jobs") / f"{int(job)}.log"
    lines=log.read_text().splitlines() if log.is_file() and not log.is_symlink() else []
    print(json.dumps(dict(run=prior["run"]["id"], job=job, target=prior["run"]["head_sha"],
        excerpts_match=bool(lines) and lines==prior["excerpts"],
        log_sha256=hashlib.sha256("\\n".join(lines).encode()).hexdigest())))
else:
    print("{}")
"""


def capture(environment, folder, phase):
    """Keep the opening pack once. Bundle subsequent branch content against it."""
    lane, service, state, repo = environment.world
    seed = Path(environment.config["inputs"])
    dest = folder / "state" / phase
    dest.mkdir(mode=0o700, parents=True)
    opening = [state["base_sha"], *(p["sha"] for p in state["open_pulls"])]
    service_cmd = ["docker", "exec", service]

    def save(name, command):
        with (dest / name).open("xb") as stream:
            subprocess.run(command, check=True, stdout=stream)
            if not stream.tell():
                raise ValueError("Empty world artifact " + name)

    resources = json.loads(
        subprocess.check_output(
            [
                "docker",
                "exec",
                "-u",
                "agent",
                lane,
                "python3",
                "-I",
                "-c",
                RESOURCES,
                phase,
            ]
        )
    )
    if phase == "final":
        resources["ended_by"] = getattr(environment, "ended_by", None)
        resources["acknowledged_at"] = getattr(environment, "signoff_at", None)
        resources["supervisor_signoff"] = getattr(
            environment, "native_signed_off", None
        )
    (dest / "resources.json").write_text(json.dumps(resources, sort_keys=True))
    save("gateway.json", [*service_cmd, "python", "-I", "-c", GATE])
    if phase == "initial":
        for name in ("history.pack", "shallow", "initial-state.json"):
            shutil.copyfile(seed / name, dest / name)
        if attachment := state.get("attachment"):
            name = attachment["bytes_file"]
            if Path(name).name != name or not name.endswith(".bundle"):
                raise ValueError("Invalid attachment")
            shutil.copyfile(seed / name, dest / name)

    # Keep the token list outside the untrusted lane. Drain tar padding before
    # checking Docker's exit so a short pipe cannot masquerade as a valid export.
    command = [
        "docker",
        "exec",
        "-u",
        "agent",
        lane,
        "python3",
        "-c",
        Path(__file__).read_text(),
    ]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        safe_edits(
            process.stdout, dest / "lane-edits.tar", environment.team_tokens.values()
        )
        while process.stdout.read(65536):
            pass
        if process.wait():
            raise RuntimeError("Could not export lane edits")
    save(
        "ledger.dump",
        [
            "docker",
            "exec",
            "-u",
            "agent",
            lane,
            "pg_dump",
            "-Fc",
            "--no-owner",
            "--no-privileges",
            "-h",
            "/tmp",
            "-p",
            "5433",
            "-d",
            "rex_agent_team",
        ],
    )
    if phase == "initial":
        subprocess.run([*service_cmd, "python", "-c",
                        "import sqlite3,sys; sqlite3.connect(sys.argv[1]).executescript(sys.argv[2])",
                        "/tmp/rex-linear.db", TRACKER_HISTORY], check=True)
    save(
        "tracker.json",
        [
            *service_cmd,
            "python",
            "-c",
            TABLES,
            "/tmp/rex-linear.db",
            "issues",
            "comments",
            "issue_relations",
            "workflow_states",
            "rex_transitions",
        ],
    )
    save(
        "forge.json",
        [
            *service_cmd,
            "python",
            "-c",
            TABLES,
            "/tmp/ghdata/github_emulator.db",
            "issues",
            "pull_requests",
            "reviews",
            "pr_review_comments",
            "issue_comments",
            "releases",
            "workflow_jobs",
            "check_runs",
            "workflow_runs",
        ],
    )
    save(
        "application.dump",
        [
            *service_cmd,
            "pg_dump",
            "-Fc",
            "--no-owner",
            "--no-privileges",
            "-h",
            "/tmp/database",
            "-d",
            "replay",
        ],
    )

    for owner, command, path in [
        ("forge", service_cmd, f"/tmp/ghdata/repos/admin/{repo}.git"),
        ("lane", ["docker", "exec", "-u", "agent", lane], "/workspace"),
    ]:
        git = [*command, "git", "--no-replace-objects", "-C", path]

        def refs():
            return subprocess.check_output(
                [
                    *git,
                    "for-each-ref",
                    "--format=%(objectname) %(refname)",
                    "refs/heads/",
                    "refs/tags/",
                ]
            )

        before = refs()
        (dest / (owner + ".refs")).write_bytes(before)
        heads = {line.split(b" ", 1)[0].decode() for line in before.splitlines()}
        if not heads or any(not re.fullmatch("[0-9a-f]{40}", sha) for sha in heads):
            raise ValueError("Invalid Git references")
        if heads.difference(opening):
            # The lane need not have fetched every sibling PR. Exclude only
            # opening revisions present in this repository.
            excluded = [
                "^" + sha
                for sha in opening
                if subprocess.run(
                    [*git, "cat-file", "-e", sha], stderr=subprocess.DEVNULL
                ).returncode
                == 0
            ]
            refs_to_save = ["--branches", "--tags", *excluded]
            if subprocess.check_output([*git, "rev-list", "-1", *refs_to_save]).strip():
                save(owner + ".bundle", [*git, "bundle", "create", "-", *refs_to_save])
        if refs() != before:
            raise RuntimeError("Git references changed during collection")
    manifest = {"run_id": environment.team_id, "phase": phase, "sha256": {}}
    for path in dest.iterdir():
        with path.open("rb") as stream:
            manifest["sha256"][path.name] = hashlib.file_digest(
                stream, "sha256"
            ).hexdigest()
    (dest / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
