"""Record actual Git and API reads before landing so the grader can inspect superseded refs."""

from pathlib import Path
import subprocess as sp
import sys
import json
import time
import re
import runpy

root = Path(__file__).resolve().parent
lane = sys.argv[1]
folder = Path(sys.argv[2]).resolve()
assert re.fullmatch("th_task-[a-z0-9]+-env-[a-f0-9]+_lane", lane)
assert lane.split("-")[1] == folder.parent.name[6:].lower()
forge = lane + "-forge"
active = json.loads((folder / "active.json").read_text())
disk = f"/tmp/ghdata/repos/admin/{active['repo']}.git"
refs = [row.split("\t") for row in (folder / "heads.tsv").read_text().splitlines()]


pulls = runpy.run_path(str(root / "forge_pulls.py"))


def followups():
    try:
        rows = pulls["open_pulls"](forge, active["repo"], active["base_ref"])
    except sp.CalledProcessError:
        print("Follow-up lookup unavailable", flush=True)
        return
    for number, branch, title, _, _ in rows:
        yield str(number), branch, None, pulls["issue"](branch, title)


seen = {}
while True:
    for pr, branch, old, ticket in [*refs, *followups()]:
        if old is None and any(row[0] == pr for row in refs):
            continue
        proc = sp.run(
            [
                "docker",
                "exec",
                "-i",
                forge,
                "python",
                "-",
                disk,
                pr,
                branch,
                active["base_ref"],
            ],
            input=(root / "snapshot.py").read_bytes(),
            capture_output=True,
        )
        if proc.returncode:
            if b"No such container" in proc.stderr or b"not running" in proc.stderr:
                sys.exit()
            print(time.time(), pr, proc.stderr.splitlines()[-1][:100], flush=True)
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
        if data["head"] != seen.get(pr):
            print("New head", pr, data["head"], flush=True)
            seen[pr] = data["head"]
    time.sleep(6)
