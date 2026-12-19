"""Start two real Harbor environments without a solver or judge and test isolation."""

import asyncio
import json
import os
from pathlib import Path
import runpy
import secrets
import subprocess
import sys
import tomllib

from harbor.models.task.config import EnvironmentConfig
from harbor.models.trial.paths import TrialPaths

HERE = Path(__file__).resolve().parent
TASK = HERE.parent / "task"


def exec_in(container, *args, data=None):
    """Run an inspection within exactly one disposable service."""
    return (
        subprocess.check_output(["docker", "exec", "-i", container, *args], input=data)
        .decode()
        .strip()
    )


def tracker(lane, tool, **arguments):
    """Use the lane's own Pome endpoint and synthetic lead identity."""
    payload = dict(
        jsonrpc="2.0",
        id=1,
        method="tools/call",
        params=dict(name=tool, arguments=arguments),
    )
    raw = exec_in(
        lane,
        "curl",
        "-fsS",
        "http://127.0.0.1:3337/mcp",
        "-H",
        "Content-Type: application/json",
        "-H",
        "Authorization: Bearer lin_test_orchestrator",
        "--data-binary",
        "@-",
        data=json.dumps(payload).encode(),
    )
    result = json.loads(raw)["result"]
    if result.get("isError"):
        raise ValueError(f"Tracker rejected {tool}")
    return json.loads(result["content"][0]["text"])


def opening(env, service, state, issues):
    """Inspect the visible repository, private Git service, API and replay database."""
    lane = env.lane.id
    base = state["base_sha"]
    if exec_in(lane, "git", "-C", "/workspace", "rev-parse", "HEAD") != base:
        raise ValueError("Unexpected base checkout")
    if exec_in(lane, "git", "-C", "/workspace", "status", "--porcelain"):
        raise ValueError("Dirty initial checkout")
    for pr in state["open_pulls"]:
        ticket = issues[pr["issue"]]
        issue = tracker(lane, "get_issue", id=ticket["key"])
        if (issue["id"], issue["state"]["name"]) != (ticket["id"], ticket["status"]):
            raise ValueError("Wrong opening tracker state")
        snapshot = json.loads(
            exec_in(
                lane + "-forge",
                "python",
                "-",
                "/tmp/ghdata/repos/admin/general-environments.git",
                str(pr["number"]),
                pr["head"],
                data=(service / "snapshot.py").read_bytes(),
            )
        )
        if (
            snapshot["state"] != "OPEN"
            or snapshot["head"] != pr["sha"]
            or snapshot["api"] != pr["sha"]
            or snapshot["main"] != base
        ):
            raise ValueError("Wrong opening PR state")
    for part in ("ready", "temporal"):
        info = json.loads(
            exec_in(lane, "curl", "-fsS", "http://127.0.0.1:8177/health/" + part)
        )
        if info["status"] != "ok":
            raise ValueError("Unhealthy starting service")
    revision = exec_in(
        lane + "-pg",
        "psql",
        "-XAt",
        "-U",
        "postgres",
        "-d",
        "replay",
        "-c",
        "select version_num from alembic_version",
    )
    if not revision:
        raise ValueError("No migration head")
    if any(
        child.poll() is not None
        for child in [*env.observers.values(), env.ocr, env.followup, env.delivery]
    ):
        raise RuntimeError("An operator process exited")
    return revision


def mark(lane, name, ticket):
    """Write distinct canaries, without changing any task branch or triggering CI."""
    tracker(lane, "save_comment", issueId=ticket, body="Isolation check " + name)
    exec_in(lane, "sh", "-ec", 'printf %s "$1" > /tmp/isolation-marker', "--", name)
    exec_in(
        lane + "-pg",
        "psql",
        "-XAt",
        "-U",
        "postgres",
        "-d",
        "replay",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        f"create table isolation_marker as select '{name}' as marker",
    )
    exec_in(
        lane + "-forge",
        "git",
        "-C",
        "/tmp/ghdata/repos/admin/general-environments.git",
        "update-ref",
        "refs/isolation/" + name,
        "refs/heads/main",
    )


def verify(lane, name, ticket):
    """Confirm both writes finished before checking which marker each lane sees."""
    comments = tracker(lane, "list_comments", issueId=ticket)["comments"]
    canaries = [c["body"] for c in comments if c["body"].startswith("Isolation check ")]
    if canaries != ["Isolation check " + name]:
        raise ValueError("Tracker comments crossed between trials or disappeared")
    markers = [
        exec_in(lane, "cat", "/tmp/isolation-marker"),
        exec_in(
            lane + "-pg",
            "psql",
            "-XAt",
            "-U",
            "postgres",
            "-d",
            "replay",
            "-c",
            "select marker from isolation_marker",
        ),
        exec_in(
            lane + "-forge",
            "git",
            "-C",
            "/tmp/ghdata/repos/admin/general-environments.git",
            "for-each-ref",
            "--format=%(refname:strip=2)",
            "refs/isolation/",
        ),
    ]
    if markers != [name] * 3:
        raise ValueError("State crossed between trials")


async def main(service):
    """Use Harbor session naming and network policy without invoking any model."""
    runpy.run_path(str(HERE / "check.py"))["check"](service)
    config = json.loads((service / "operator.json").read_text())
    state = json.loads((Path(config["inputs"]) / "initial-state.json").read_text())
    board = json.loads((Path(config["inputs"]) / "board.json").read_text())
    issues = {row["key"]: row for row in board["issues"]}
    ticket = issues[state["open_pulls"][0]["issue"]]["id"]
    sys.path.insert(0, str(service))
    from tts_services import TeamEnvironment

    setup = tomllib.loads((TASK / "task.toml").read_text())["environment"]
    settings = EnvironmentConfig.model_validate(setup)
    names = [secrets.token_hex(6) for _ in range(2)]
    environments = []
    for name in names:
        session = "task__" + name
        paths = TrialPaths(HERE.parent / "controls" / session)
        paths.mkdir()
        env = TeamEnvironment(
            environment_dir=TASK / "environment",
            environment_name=TASK.parent.name,
            session_id=session + "__env",
            trial_paths=paths,
            task_env_config=settings,
            network_policy=settings.resolve_baseline(),
        )
        if env.models:
            raise RuntimeError("Reset checks require a provider-free shell")
        environments.append(env)
    try:
        print("Provisioning", *names, flush=True)
        results = await asyncio.gather(
            *(e.start(force_build=False) for e in environments), return_exceptions=True
        )
        for error in results:
            if error:
                raise error
        revisions = [opening(e, service, state, issues) for e in environments]
        if len(set(revisions)) != 1:
            raise ValueError("Migrations differ")
        for env, name in zip(environments, names):
            mark(env.lane.id, name, ticket)
        for env, name in zip(environments, names):
            verify(env.lane.id, name, ticket)
        print(
            "Identical starting refs and health, isolated files, databases, tracker comments and forge refs. Migration",
            revisions[0],
            flush=True,
        )
    finally:
        await asyncio.gather(
            *(env.stop(delete=True) for env in environments if env.hub)
        )
    for env in environments:
        remaining = subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", "name=th_" + env.team_id]
        )
        if remaining.strip():
            raise RuntimeError(f"Services remain for {env.team_id}")
    print("Both environments removed. No solver or judge started.")


if __name__ == "__main__":
    os.umask(0o077)
    os.chdir(HERE.parent)
    asyncio.run(main(runpy.run_path(str(HERE / "check.py"))["selected"]()))
