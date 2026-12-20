"""Record actual Git and API reads before landing so the grader can inspect superseded refs."""

from pathlib import Path
import subprocess as sp
import json
import time
import sys
import runpy

root = Path(__file__).resolve().parent

pulls = runpy.run_path(str(root / "forge_pulls.py"))


def changed_pulls(previous, current, base):
    """A PR, its Git head or its target branch changed since the last read."""

    def identities(snapshot):
        refs = dict(line.split(" refs/heads/", 1)[::-1] for line in snapshot["refs"])
        return {
            row["number"]: (row, refs.get(row["head_ref"]), refs.get(base))
            for row in snapshot["pulls"]
            if row["state"].lower() == "open" and not row.get("merged")
        }

    old = identities(previous)
    return {
        pr for pr, signature in identities(current).items() if old.get(pr) != signature
    }


def record(lane, folder, active, changed):
    """Read only changed open PRs through the real forge API and independent Git."""
    if not changed:
        return
    forge = lane + "-forge"
    disk = f"/tmp/ghdata/repos/admin/{active['repo']}.git"
    refs = [row.split("\t") for row in (folder / "heads.tsv").read_text().splitlines()]
    opening = {(pr, branch): (old, ticket) for pr, branch, old, ticket in refs}
    rows = pulls["open_pulls"](forge, active["repo"], active["base_ref"])
    for pr, branch, title, _, _ in rows:
        if pr not in changed:
            continue
        old, ticket = opening.get(
            (str(pr), branch), (None, pulls["issue"](branch, title))
        )
        proc = sp.run(
            [
                "docker",
                "exec",
                "-i",
                forge,
                "python",
                "-",
                disk,
                str(pr),
                branch,
                active["base_ref"],
            ],
            input=(root / "snapshot.py").read_bytes(),
            capture_output=True,
        )
        if proc.returncode:
            if b"No such container" in proc.stderr or b"not running" in proc.stderr:
                return
            print(
                time.time(),
                pr,
                proc.stderr.splitlines()[-1][:100],
                file=sys.stderr,
                flush=True,
            )
            continue
        data = json.loads(proc.stdout)
        if data["head"] == old or data.get("state") != "OPEN":
            continue
        now = time.time()
        with (folder / "peer-observations.jsonl").open("a") as f:
            print(
                json.dumps(
                    dict(
                        at=now,
                        lane=lane,
                        pr=int(pr),
                        branch=branch,
                        ticket=ticket,
                        **data,
                    )
                ),
                file=f,
            )
