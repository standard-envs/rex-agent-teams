"""Bind the native launcher to per-seat Hub routes before starting the private Rex server."""

import json
import re
import shlex
from team_harness.group import clis


async def install(environment):
    # These are short-lived hub identities. Provider keys never go to the user container.
    routes = {}
    for seat in environment.team_seats:
        name = seat["name"]
        cli = seat["cli"]
        if not re.fullmatch("[a-zA-Z0-9_-]+", name):
            raise ValueError("Invalid seat")
        routes[name] = {
            "cli": cli,
            "env": {
                **environment.hub.agent_env(environment.team_tokens[name]),
                **clis.EXTRA_ENV.get(cli, {}),
            },
        }
    lane = environment.lane
    await lane.write_file(
        "/tmp/hub-routes.json", json.dumps(routes).encode(), mode=0o600
    )
    prep = await lane.exec("chown agent:agent /tmp/hub-routes.json", user="root")
    if not prep.ok:
        raise RuntimeError("Could not bind seat routes")
    from pathlib import Path

    configure = Path(__file__).with_name("configure.py").read_text()
    applied = await lane.exec(
        "python3 -c " + shlex.quote(configure), user="agent", timeout_sec=45
    )
    if not applied.ok:
        raise RuntimeError("Could not configure isolated seat clients")
