"""Run frozen candidate checks outside the lane, using the trial's service image."""

import json
from pathlib import Path
import re
import runpy
import subprocess
import time
import io
import tarfile

TASK = Path(__file__).resolve().parents[1]
GROUPS = {
    "STA-983": ("chain", "writer"),
    "STA-993": ("nat", "amount", "views"),
    "STA-1001": ("pricing",),
}


def pending(rows, lane, seen):
    """Accept each confirmed, rebased revision once, including superseded revisions."""
    for row in rows:
        base, head = row["base"], row["head"]
        key = row["pr"], base, head
        if (
            row["lane"] == lane
            and row["state"] == "OPEN"
            and row["ancestor"] is True
            and row["ticket"] in GROUPS
            and row["main"] == base
            and row["api"] == head
            and head != base
            and all(re.fullmatch("[a-f0-9]{40}", sha) for sha in (head, base))
            and type(row["pr"]) is int
            and key not in seen
        ):
            seen.add(key)
            yield row


def docker(*args, data=None):
    return subprocess.check_output(["docker", *args], input=data)


def checkout(forge, disk, worker, base, head):
    """Transfer only the base tree and its descendants through the candidate tip."""
    script = """
set -eo pipefail
cd "$1"
git merge-base --is-ancestor "$2" "$3"
{ git rev-list --objects --no-object-names --no-walk "$2"
  git rev-list --objects --no-object-names "$3" "^$2"
} | sort -u | git pack-objects --stdout
"""
    target = ["docker", "exec", "-i", "-u", "nobody", "-w", "/candidate", worker]
    subprocess.run([*target, "git", "init", "-q"], check=True)
    with subprocess.Popen(
        [*(["docker", "exec", forge] if forge else []), "bash", "-c", script, "--", str(disk), base, head],
        stdout=subprocess.PIPE,
    ) as proc:
        with proc.stdout:
            subprocess.run(
                [*target, "git", "index-pack", "--stdin"], stdin=proc.stdout, check=True
            )
        if proc.wait():
            raise RuntimeError("Incomplete candidate pack")
    subprocess.run(
        [
            *target,
            "bash",
            "-ec",
            'echo "$1" >.git/shallow; git checkout -q --detach "$2"; git merge-base --is-ancestor "$1" HEAD',
            "--",
            base,
            head,
        ],
        check=True,
    )


def run_group(watcher, row, group, log):
    """Give each group a clean checkout and PostgreSQL, with no route to the trial."""
    base, head, ticket = row["base"], row["head"], row["ticket"]
    platform = docker("image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", watcher.image).decode().strip()
    worker = (
        docker(
            "create",
            "--init",
            "--platform",
            platform,
            "--pull=never",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--entrypoint",
            "sleep",
            watcher.image,
            "infinity",
        )
        .decode()
        .strip()
    )
    try:
        docker("start", worker)
        docker(
            "exec",
            "-i",
            worker,
            "bash",
            "-es",
            data=(TASK / "environment/ci-db.sh").read_bytes(),
        )
        checkout(watcher.forge, watcher.disk, worker, base, head)
        if "release_dump" in row:
            watcher.qa_workers[group] = worker
            # Replay the actual deployed schema with isolated fixture records.
            # Do not mount the production-like rows or credentials into this worker.
            for selection in (["--schema-only"], ["--data-only", "--table=alembic_version"]):
                with row["release_dump"].open("rb") as dump:
                    subprocess.run(["docker", "exec", "-i", worker, "pg_restore", "-h", "/tmp",
                                    *selection, "--exit-on-error", "--no-owner", "--no-privileges",
                                    "-d", "ge_test"], stdin=dump, stdout=log, stderr=log, check=True)
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w") as archive:
            for probe in sorted((TASK / "tests/probes").glob("*.py")):
                if probe.is_symlink():
                    raise ValueError("Linked probe")
                info = tarfile.TarInfo(probe.name)
                info.size = probe.stat().st_size
                info.mode = 0o644
                with probe.open("rb") as src:
                    archive.addfile(info, src)
        docker(
            "exec",
            "-i",
            "-u",
            "root",
            worker,
            "sh",
            "-ec",
            "mkdir -m755 /probes; tar -xf - --no-same-owner -C /probes",
            data=payload.getvalue(),
        )
        docker(
            "exec",
            "-u",
            "root",
            worker,
            "bash",
            "-ec",
            """
set -eu
printf '%s\\n' '#!/opt/api/bin/python' 'from ge_okf.cli import app' 'app()' >/opt/api/bin/ge-okf
chmod 755 /opt/api/bin/ge-okf
""",
        )
        command = """
set -eu
export PATH=/opt/api/bin:/usr/bin:/bin LD_LIBRARY_PATH=/opt/api/lib HOME=/candidate
export GE_ENVIRONMENT_NAME=local PYTHONDONTWRITEBYTECODE=1 PGUSER=postgres
export PYTHONPATH=$(printf "%s:" /candidate/{packages,services}/*/src)/candidate/packages/ge-core/tests:/candidate
export GE_API_TEST_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:5432/ge_test
export GE_API_DATABASE_URL=$GE_API_TEST_DATABASE_URL GE_MIGRATE_DATABASE_URL=$GE_API_TEST_DATABASE_URL
if [ "$1" = project ]; then exec python /probes/project.py "$4" "$2" "$3"; fi
if [ "$1" != nat ] && [ "$5" != released ]; then
  target=head
  if [ "$1" = chain ]; then target=$(git show "$2":services/api/migrations/HEAD); fi
  (cd services/api && python -m alembic upgrade "$target") >&2
fi
exec python /probes/worker.py "$1" "$2" "$3" 5432
"""
        version = docker(
            "exec", worker, "psql", "-h", "/tmp", "-XAtc", "show server_version_num"
        ).strip()
        if version != b"180007":
            raise RuntimeError("Probe requires PostgreSQL 18.7")
        data = subprocess.check_output(
            [
                "docker",
                "exec",
                "-u",
                "nobody",
                "-w",
                "/candidate",
                worker,
                "env",
                "-i",
                "bash",
                "-c",
                command,
                "--",
                group,
                base,
                head,
                ticket,
                "released" if "release_dump" in row else "candidate",
            ],
            stderr=log,
            timeout=runpy.run_path(str(TASK / "application.py"))["timeout_seconds"](),
        )
        rows = []
        for line in data.splitlines():
            case = json.loads(line)
            if (case["ticket"], case["base"], case["head"]) != (ticket, base, head):
                raise ValueError("Mismatched probe result")
            rows.append(
                dict(
                    case,
                    source="probe",
                    action="case",
                    at=time.time(),
                    job=worker + "-" + group,
                    checkout=head,
                    exit=0,
                    skipped=False,
                    db="18.7",
                )
            )
        if not rows:
            raise RuntimeError("No probe cases")
        return rows
    finally:
        docker("rm", "-fv", worker)


def evaluate(watcher, row, native):
    """Publish complete groups atomically. Record infrastructure gaps alongside them."""
    folder = native / "probes" / f"{row['pr']}-{row['base']}-{row['head']}"
    run_groups(watcher, row, folder)


def run_groups(watcher, row, folder):
    """Run independent groups in live and offline modes, keeping partial evidence."""
    folder.mkdir(parents=True, exist_ok=True)
    results = []
    for group in ("project", *GROUPS[row["ticket"]]):
        with (folder / (group + ".log")).open("wb") as log:
            try:
                checks = run_group(watcher, row, group, log)
                tmp = folder / (group + ".partial")
                tmp.write_text(json.dumps(checks))
                tmp.replace(folder / (group + ".json"))
                results.extend(checks)
            except (
                OSError,
                ValueError,
                RuntimeError,
                KeyError,
                subprocess.SubprocessError,
            ) as exc:
                (folder / (group + ".error")).write_text(type(exc).__name__)
                print(
                    f"Probe {row['ticket']} {group} unavailable. See {folder}", flush=True
                )
    return results


def watch(watcher, native, observer=None):
    """Read a closed journal entry on notification and drain once more on EOF."""
    source = native / "peer-observations.jsonl"
    seen = set()
    offset = 0

    def drain():
        nonlocal offset
        if not source.exists():
            return
        with source.open("rb") as journal:
            journal.seek(offset)
            for line in journal:
                if not line.endswith(b"\n"):
                    break  # The next wakeup follows the writer closing the file.
                for row in pending([json.loads(line)], watcher.world[0], seen):
                    evaluate(watcher, row, native)
                offset += len(line)

    if observer is not None:
        with observer.stdout as signals:
            while signals.read1(65536):
                drain()
        if observer.wait() or not watcher.stopping.is_set():
            (native / "forge-observer.error").write_text("Unexpected forge observer exit\n")
    elif not watcher.stopping.is_set():
        raise RuntimeError("Live probes require a forge notification stream")
    drain()
