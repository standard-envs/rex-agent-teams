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
