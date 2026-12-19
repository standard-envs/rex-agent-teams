"""Configure native clients without writing a shared credential file in the lane."""

import asyncio
import json
from pathlib import Path
import re
import shlex
from team_harness.group import clis
from runtime_world import docker

HERE = Path(__file__).resolve().parent


async def install(environment):
    """Deliver each ephemeral Hub identity once, during trusted startup only."""
    routes = {}
    for seat in environment.team_seats:
        name = seat["name"]
        cli = seat["cli"]
        if not re.fullmatch("[a-zA-Z0-9_-]+", name) or name in routes:
            raise ValueError("Invalid or duplicate seat")
        routes[name] = {
            "cli": cli,
            "env": {
                **environment.hub.agent_env(environment.team_tokens[name]),
                **clis.EXTRA_ENV.get(cli, {}),
            },
        }
    lane = environment.lane
    await lane.write_file(
        "/root/rex-start.json", json.dumps(routes).encode(), mode=0o600
    )
    await asyncio.to_thread(
        docker,
        "exec",
        "-d",
        "-u",
        "root",
        lane.id,
        "python3",
        "-I",
        "-c",
        (HERE / "dispatch.py").read_text(),
    )
    # Settings are shared by the native Rex session. Pi resolves the variable
    # name from the CLI process at launch, so no token enters its models file.
    public = {
        name: dict(cli=row["cli"], proxy=row["env"]["TEAM_MODEL_PROXY"])
        for name, row in routes.items()
    }
    configure = (HERE / "configure.py").read_text()
    command = ["python3", "-I", "-c", configure, json.dumps(public)]
    if environment.preflight:
        command.append("--preflight")
    applied = await lane.exec(shlex.join(command), user="agent", timeout_sec=45)
    if not applied.ok:
        raise RuntimeError("Could not configure isolated seat clients")
