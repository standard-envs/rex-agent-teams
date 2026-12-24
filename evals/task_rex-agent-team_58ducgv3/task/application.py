"""Restore the opening schema and run the checkout's API inside its services sidecar."""

import hashlib
import math
import os
import tomllib
import json
from pathlib import Path
import re
import secrets
import subprocess


#: Where this project keeps its API, how it is served, and the file naming its last migration.
#: The project's database as the recorded run found it. Without one, its migrations build an empty one.
DATABASE = Path(__file__).parent / "environment/initial_state/application.dump"
API_DIRECTORY = "services/api"
API_MODULE = "ge_api.main:app"
SCHEMA_HEAD = "services/api/migrations/HEAD"


def verify_schema(expected, current, report):
    """Require agreement between the checkout, Alembic's table and the migration report."""
    if (
        not expected
        or expected != current
        or not report.endswith(f", head {expected}, 0 pending")
    ):
        raise ValueError(
            f"Schema mismatch: expected {expected}, read {current}, report {report}"
        )


def timeout_seconds():
    """Use the task's environment budget unless the rehearsal sets one explicitly."""
    value = os.getenv("REX_REHEARSAL_TIMEOUT_SECONDS")
    if value is None:
        task = tomllib.loads(Path(__file__).with_name("task.toml").read_text())
        value = task["environment"]["build_timeout_sec"]
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Expected a positive, finite rehearsal timeout")
    return seconds


def execute(service, *args, data=None, user="postgres", timeout=None):
    return subprocess.check_output(
        ["docker", "exec", "-i", "--user", user, service, *args],
        input=data,
        timeout=timeout,
    )


def sql(service, query, database="replay"):
    return (
        execute(
            service,
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-h",
            "/tmp/database",
            "-d",
            database,
            data=query.encode(),
        )
        .decode()
        .strip()
    )


def extract(service, revision, repo, destination, directory="/candidate"):
    """Stream the restored Git revision to an unprivileged application account."""
    if not re.fullmatch("[0-9a-f]{40}", revision) or not re.fullmatch(r"[\w.-]+", repo):
        raise ValueError("Invalid application revision or repository")
    command = [
        "docker",
        "exec",
        service,
        "git",
        "-C",
        f"/tmp/ghdata/repos/admin/{repo}.git",
        "archive",
        revision,
    ]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as archive:
        with archive.stdout:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    "--user",
                    "nobody",
                    destination,
                    "tar",
                    "xf",
                    "-",
                    "--no-same-owner",
                    "-C",
                    directory,
                ],
                stdin=archive.stdout,
                check=True,
            )
        if archive.wait():
            raise RuntimeError("Cannot extract the requested commit")


def checkout(service, revision, repo, directory="/candidate"):
    """Require the selected API to match the packaged dependencies."""
    extract(service, revision, repo, service, directory)
    frozen = json.loads(
        (Path(__file__).parent / "environment/services/api-lock.json").read_text()
    )
    if (
        hashlib.sha256(read(service, "uv.lock", directory)).hexdigest()
        != frozen["lock"]
    ):
        raise ValueError("Build dependency locks for the selected application checkout")


def read(service, path, directory="/candidate"):
    return execute(service, "cat", directory + "/" + path, user="nobody")


def configure(service):
    """Create disposable logins. Only the migration process receives DDL privileges."""
    spec = json.loads(read(service, "services/zero/publication.json"))
    login, pub = spec["zero_server_db_login"], spec["publication"]
    if not re.fullmatch(r"[\w.@-]+", login) or not re.fullmatch(r"\w+", pub):
        raise ValueError("Invalid publication identifier")
    secrets_by_role = {
        name: secrets.token_hex(24) for name in ("gym_migrator", "gym_runtime")
    }
    for role, password in secrets_by_role.items():
        sql(service, f"CREATE ROLE {role} LOGIN PASSWORD '{password}';", "postgres")
    sql(
        service,
        f'CREATE ROLE "{login}" NOLOGIN; CREATE DATABASE replay OWNER gym_migrator;',
        "postgres",
    )
    if DATABASE.is_file():
        # It brings its own extension, publication, owners and grants.
        execute(service, "pg_restore", "--exit-on-error", "-h", "/tmp/database", "-d", "replay", data=DATABASE.read_bytes())
        return secrets_by_role
    sql(
        service,
        f'CREATE EXTENSION vector; CREATE PUBLICATION "{pub}"; ALTER PUBLICATION "{pub}" OWNER TO gym_migrator;',
    )
    return secrets_by_role


# Inherit no forge settings or credentials. Pass local database URLs over stdin.
ENVIRONMENT = """
set -eu
cd "$1/services/api"
export PATH=/opt/api/bin:/usr/bin:/bin LD_LIBRARY_PATH=/opt/api/lib
export PYTHONDONTWRITEBYTECODE=1 HOME="$1" GE_ENVIRONMENT_NAME=local
export PYTHONPATH="$1:$1/services/api/src:$1/services/worker/src"
for package in "$1"/packages/*/src; do PYTHONPATH="$PYTHONPATH:$package"; done
read -r GE_API_DATABASE_URL
export GE_API_DATABASE_URL
"""


def application(service, role, password, script, directory="/candidate"):
    url = f"postgresql+asyncpg://{role}:{password}@127.0.0.1:5432/replay"
    return execute(
        service,
        "env",
        "-i",
        "/bin/bash",
        "-ec",
        ENVIRONMENT + script,
        "--",
        directory,
        data=(url + "\n").encode(),
        user="nobody",
    )


def migrate(service, password, directory="/candidate"):
    """Apply the project's own migration chain to the existing per-run database."""
    target = read(service, SCHEMA_HEAD, directory).decode().strip()
    report = (
        application(
            service,
            "gym_migrator",
            password,
            """
export GE_MIGRATE_DATABASE_URL="$GE_API_DATABASE_URL"
python scripts/migrate.py
python scripts/migrations_report.py
""",
            directory,
        )
        .decode()
        .splitlines()[-1]
    )
    current = sql(service, "SELECT version_num FROM alembic_version")
    verify_schema(target, current, report)
    sql(
        service,
        """GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO gym_runtime;
                    GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO gym_runtime;""",
    )
    print("Verified", report, flush=True)
    return report


def serve(service, password, directory="/candidate"):
    """Use only the runtime role after application migrations are complete."""
    sql(
        service,
        """INSERT INTO users (user_id, role, display_name)
                    VALUES ('dev-contributor','contributor','Dev Contributor')
                    ON CONFLICT (user_id) DO NOTHING""",
    )
    if (
        sql(service, "SELECT has_schema_privilege('gym_runtime','public','CREATE')")
        != "f"
    ):
        raise RuntimeError("Application login has DDL privileges")
    application(
        service,
        "gym_runtime",
        password,
        """
python -m uvicorn ge_api.main:app --host 127.0.0.1 --port 8177 >"$1/api.log" 2>&1 </dev/null &
echo $! >"$1/api.pid"
""",
        directory,
    )


def launch(service, revision, repo):
    """Start the API at the opening commit without writing rehearsal markers."""
    checkout(service, revision, repo)
    keys = configure(service)
    migrate(service, keys["gym_migrator"])
    serve(service, keys["gym_runtime"])


def wait_for_api(service, directory="/candidate"):
    """Report Docker memory failures at startup, before Harbor tries collection."""
    try:
        _wait_for_listener(service, directory)
    except subprocess.CalledProcessError as exc:
        try:
            oom = subprocess.check_output(
                ["docker", "inspect", "--format", "{{.State.OOMKilled}}", service],
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            oom = None
        if oom == b"true":
            raise RuntimeError(
                f"API failed to start. Docker ran out of memory in {service}. "
                "Stop old retained trials or increase Docker memory."
            ) from exc
        raise


def _wait_for_listener(service, directory):
    """Wait for the listener while the application is alive. The worker checks HTTP."""
    execute(
        service,
        "python",
        "-c",
        """
from pathlib import Path
import os, socket, time, sys
pid = int((Path(sys.argv[1])/"api.pid").read_text())
deadline = time.monotonic() + float(sys.argv[2])
while time.monotonic() < deadline:
    try:
        os.kill(pid, 0)
        if (Path("/proc")/str(pid)/"stat").read_text().split()[2] == "Z":
            raise ProcessLookupError
    except (FileNotFoundError, ProcessLookupError):
        raise SystemExit("The application exited before listening on port 8177")
    try:
        with socket.create_connection(("127.0.0.1", 8177), timeout=max(0, deadline-time.monotonic())):
            break
    except ConnectionRefusedError:
        time.sleep(0.25)
else:
    raise SystemExit("API did not bind port 8177. See " + sys.argv[1] + "/api.log")
""",
        directory,
        str(timeout_seconds()),
        user="nobody",
    )


def probe(lane, service, name, *, write, previous_id=None):
    """Prove a worker can create an organization through HTTP and see the committed row."""
    import uuid

    output = (
        execute(
            lane,
            "python3",
            "-",
            name,
            "write" if write else "absent",
            str(timeout_seconds()),
            timeout=timeout_seconds(),
            user="agent",
            data=(Path(__file__).parent / "environment/api_probe.py").read_bytes(),
        )
        .decode()
        .strip()
    )
    if write:
        identifier = uuid.UUID(output)
        owner = sql(
            service,
            f"""SELECT o.name || '/' || m.role::text FROM organizations o
            JOIN organization_members m USING (organization_id)
            WHERE o.organization_id='{identifier}' AND m.user_id='dev-contributor' """,
        )
        if owner != name + "/owner":
            raise ValueError(
                "API response disagrees with stored organization membership"
            )
        print(
            "Organization creation, HTTP readback and database owner verified.",
            flush=True,
        )
        return identifier
    identifier = uuid.UUID(str(previous_id))
    if (
        sql(
            service,
            f"SELECT EXISTS (SELECT 1 FROM organizations WHERE organization_id='{identifier}')",
        )
        != "f"
    ):
        raise ValueError("First trial organization leaked into second database")
    print("Organization absent from second trial via API and SQL.", flush=True)
