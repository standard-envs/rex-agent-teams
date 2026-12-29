"""Run the Deploy that ships the gateway migration from outside the participant world."""

import asyncio
import json
import time

from runtime_world import docker, ENV


def show(watcher, command, record):
    """Write one state of the Deploy into the forge the team reads with gh."""
    docker(
        "exec", "-i", watcher.forge, "python", "-", command, watcher.repo.split("/")[-1], json.dumps(record),
        data=(ENV / "deploy_run.py").read_bytes(),
    )


async def open_deploy(environment, watcher):
    """Start the lane with the Deploy on its last job, before any seat can look."""
    record = environment.config.get("deployment")
    if record:
        await asyncio.to_thread(show, watcher, "open", record)
        environment.deploy_opened = time.monotonic()


async def finish_deploy(environment, watcher, logs, stop):
    """End the last job after the time it really took, unless the run ends first."""
    record = environment.config.get("deployment")
    if not record:
        return
    last = record["jobs"][-1]
    remaining = last["end"] - last["start"] - (time.monotonic() - environment.deploy_opened)
    try:
        await asyncio.wait_for(stop.wait(), timeout=max(0, remaining))
        return
    except TimeoutError:
        pass
    await asyncio.to_thread(show, watcher, "finish", record)
    (logs / "deployment.json").write_text(
        json.dumps(dict(run_id=environment.team_id, run=record["run"]["id"], finished_at=time.time()))
    )
