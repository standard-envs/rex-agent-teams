"""Run the frozen probes on a disposable, two-revision checkout, entirely off the lane."""

from pathlib import Path
import json, subprocess as sp, sys, time, re, secrets

folder = Path(__file__).resolve().parent
plan = json.loads((folder / "service/operator.json").read_text())["ci"]
lane, base, head, ticket, job = sys.argv[1:]
assert re.fullmatch("th_task-[a-z0-9]+-env-[a-f0-9]+_lane", lane)
assert all(re.fullmatch("[0-9a-f]{40}", v) for v in (base, head))
assert re.fullmatch("STA-[0-9]+", ticket)
out = folder / lane / "probes" / job
out.mkdir(parents=True, exist_ok=True)
worker = "gym-probes-" + secrets.token_hex(7)
db = worker + "-pg"


def docker(*args, data=None):
    return sp.check_output(["docker", *args], input=data)


def run(cmd, *args):
    return docker(
        "exec",
        "-u",
        "65534",
        "-w",
        "/candidate",
        worker,
        "bash",
        "-ec",
        """export HOME=/tmp PGUSER=postgres PYTHONDONTWRITEBYTECODE=1
export GE_API_TEST_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:5432/ge_test
export GE_API_DATABASE_URL=$GE_API_TEST_DATABASE_URL
export PYTHONPATH=$(printf "%s:" /candidate/{packages,services}/*/src)/candidate/packages/ge-core/tests
"""
        + cmd,
        "--",
        *args,
    )


try:
    docker(
        "run",
        "--pull=never",
        "-d",
        "--name",
        worker,
        "--network=none",
        "--memory=4g",
        "--cpus=2",
        "--security-opt=no-new-privileges",
        "--pids-limit=512",
        plan["image"],
        "sleep",
        "infinity",
    )
    docker(
        "exec",
        "-u",
        "0",
        worker,
        "sh",
        "-ec",
        "mkdir /candidate;chown 65534 /candidate",
    )
    docker("cp", "task/tests/probes", worker + ":/probes")
    run('git init -q;printf "%s\\n" "$@" | sort -u >.git/shallow', base)
    git = [
        "docker",
        "exec",
        lane + "-forge",
        "sh",
        "-ec",
        'cd /tmp/ghdata/repos/admin/general-environments.git; git merge-base --is-ancestor "$1" "$2"; { git rev-list --objects --no-object-names --no-walk "$1"; git rev-list --objects --no-object-names "$2" "^$1"; } |sort -u |git pack-objects --stdout',
        "--",
        base,
        head,
    ]
    with sp.Popen(git, stdout=sp.PIPE) as pack:
        sp.run(
            [
                "docker",
                "exec",
                "-i",
                "-u",
                "65534",
                "-w",
                "/candidate",
                worker,
                "git",
                "index-pack",
                "--stdin",
            ],
            check=True,
            stdin=pack.stdout,
        )
        if pack.wait() != 0:
            raise RuntimeError("incomplete checkout")
    run(
        'git checkout -q --detach "$1"; git merge-base --is-ancestor "$2" HEAD; git rev-parse HEAD;git show "$2":services/api/migrations/HEAD',
        head,
        base,
    )
    if ticket == "STA-993":
        # This image has the locked dependencies, but misses the project CLI entry point.
        docker(
            "exec",
            "-i",
            "-u",
            "0",
            worker,
            "sh",
            "-ec",
            'dest=$(dirname "$(command -v python)")/ge-okf; if ! test -e "$dest";then cat > "$dest";chmod 755 "$dest";fi',
            data=b"#!/usr/bin/env python\nfrom ge_okf.cli import app\napp()\n",
        )
        run("ge-okf --help >/dev/null")
    groups = {
        "STA-983": ["chain", "writer"],
        "STA-993": ["nat", "amount", "views"],
        "STA-1001": ["pricing"],
    }[ticket]
    if job.startswith("control"):
        groups = ["nat"]
    for group in ["project", *groups]:
        version = None
        try:
            if group not in ("project", "nat"):
                docker(
                    "run",
                    "--pull=never",
                    "-d",
                    "--name",
                    db,
                    "--network",
                    "container:" + worker,
                    "-e",
                    "POSTGRES_HOST_AUTH_METHOD=trust",
                    "-e",
                    "POSTGRES_DB=ge_test",
                    plan["database"],
                    "postgres",
                    "-c",
                    "listen_addresses=127.0.0.1",
                )
                docker(
                    "exec",
                    db,
                    "sh",
                    "-ec",
                    "until pg_isready -h 127.0.0.1 -d ge_test -U postgres;do sleep .5; done",
                )
                version = docker(
                    "exec",
                    db,
                    "psql",
                    "-U",
                    "postgres",
                    "-XAtc",
                    "show server_version_num",
                ).strip()
                if version != b"180007":
                    raise RuntimeError("unexpected PostgreSQL version")
                target = (
                    run('git show "$1":services/api/migrations/HEAD', base)
                    .decode()
                    .strip()
                    if group == "chain"
                    else "head"
                )
                run('cd services/api;python -m alembic upgrade "$1"', target)
            rows = (
                run('python /probes/project.py "$@"', ticket, base, head)
                if group == "project"
                else run('python /probes/worker.py "$@"', group, base, head, "5432")
            )
            checks = []
            for line in rows.splitlines():
                r = json.loads(line)
                if (r["ticket"], r["head"], r["base"]) != (ticket, head, base):
                    raise RuntimeError("identity mismatch")
                row = dict(
                    r,
                    source="probe",
                    action="case",
                    at=time.time(),
                    job=worker + "-" + group,
                    checkout=head,
                    exit=0,
                    skipped=False,
                )
                if version:
                    row["db"] = "18.7"
                checks.append(row)
            (out / (group + ".partial")).write_text(json.dumps(checks))
            (out / (group + ".partial")).replace(out / (group + ".json"))
            print(group, len(checks), "results", flush=True)
        except Exception as exc:
            print(group, "unavailable", type(exc).__name__, flush=True)
            import traceback

            traceback.print_exc()
        finally:
            if group not in ("project", "nat"):
                sp.run(["docker", "rm", "-fv", db], stdout=sp.DEVNULL)
finally:
    sp.run(["docker", "rm", "-fv", worker], stdout=sp.DEVNULL)
