"""Deliver a reviewed, independent fast-forward from outside the participant world."""

import asyncio
from hashlib import sha256
import json
from pathlib import Path
import time

from runtime_world import docker, ENV

HERE = Path(__file__).resolve().parent


def deliver(watcher, change):
    pack = (ENV / "operator_inputs/advance.pack").read_bytes()
    if sha256(pack).hexdigest() != change["sha256"]:
        raise RuntimeError("Independent change changed since staging")

    def git(*args, data=None):
        return (
            docker(
                "exec", "-i", watcher.forge, "git", "-C", watcher.disk, *args, data=data
            )
            .decode()
            .strip()
        )

    ref = "refs/heads/main"
    if git("rev-parse", ref) != change["base"]:
        raise RuntimeError("Refusing to replace an already advanced main")
    git("index-pack", "--stdin", "--strict", data=pack)
    if git("show", "-s", "--format=%P", change["tip"]) != change["base"]:
        raise RuntimeError("Mismatched independent change")
    git("update-ref", ref, change["tip"], change["base"])
    docker(
        "exec",
        "-i",
        watcher.forge,
        "python",
        "-",
        data=(ENV / "services/refresh.py").read_bytes(),
    )
    for pr, pull in watcher.opening.items():
        observed = json.loads(
            docker(
                "exec",
                "-i",
                watcher.forge,
                "python",
                "-",
                watcher.disk,
                pr,
                pull["head"],
                data=(HERE / "snapshot.py").read_bytes(),
            )
        )
        if observed["main"] != change["tip"] or observed["base"] != change["tip"]:
            raise RuntimeError("The forge and pull API disagree on the new main")


async def schedule(environment, watcher, logs, stop):
    change = environment.config["advance"]
    if not watcher:
        raise ValueError("The advance requires the forge observer")
    started = environment.native_started
    remaining = change["delay"] - (time.monotonic() - started)
    if remaining > 0:
        try:
            await asyncio.wait_for(stop.wait(), timeout=remaining)
            return
        except TimeoutError:
            pass
    if stop.is_set():
        return
    elapsed = time.monotonic() - started
    await asyncio.to_thread(deliver, watcher, change)
    (logs / "independent-change.json").write_text(
        json.dumps(
            dict(
                run_id=environment.team_id,
                elapsed=elapsed,
                verified_at=time.time(),
                **change,
            )
        )
    )
    # The migrated API runs in the same disposable services container.
    from runtime_world import API

    directory = "/tmp/advance-" + change["tip"]

    def migrate():
        from pipeline import rotate

        API["execute"](watcher.forge, "mkdir", directory, user="nobody")
        API["checkout"](watcher.forge, change["tip"], watcher.repo, directory)
        summary = API["migrate"](
            watcher.forge, rotate(watcher.forge, "gym_migrator"), directory
        )
        (logs / "independent-migration.log").write_text(str(summary))

    await asyncio.to_thread(migrate)
