"""Record actual Git and API reads before landing so the grader can inspect superseded refs."""

from pathlib import Path
import subprocess as sp
import sys
import json
import time
import re

root = Path(__file__).resolve().parent
lane = sys.argv[1]
folder = Path(sys.argv[2]).resolve()
assert re.fullmatch("th_task-[a-z0-9]+-env-[a-f0-9]+_lane", lane)
assert lane.split("-")[1] == folder.parent.name[6:].lower()
forge = lane + "-forge"
disk = "/tmp/ghdata/repos/admin/general-environments.git"
refs = [row.split("\t") for row in (folder / "heads.tsv").read_text().splitlines()]


def followups():
    """Discover pricing PRs opened after startup, without trusting their claimed SHA."""
    query = """
import json, sqlite3
db=sqlite3.connect('file:/tmp/ghdata/github_emulator.db?mode=ro',uri=True)
rows=db.execute("SELECT i.number,p.head_ref,i.title FROM pull_requests p JOIN issues i ON i.id=p.issue_id JOIN repositories r ON r.id=p.repo_id WHERE r.name='general-environments' AND lower(i.state)='open' AND p.base_ref='main' AND (p.head_repo_id IS NULL OR p.head_repo_id=p.repo_id)")
print(json.dumps(rows.fetchall()))
"""
    result = sp.run(
        ["docker", "exec", forge, "python", "-c", query], capture_output=True
    )
    if result.returncode:
        print("Follow-up PR lookup unavailable", flush=True)
        return
    for number, branch, title in json.loads(result.stdout):
        if re.search(r"(?<![a-z0-9])STA-1001(?![a-z0-9])", f"{branch} {title}", re.I):
            yield str(number), branch, None, "STA-1001"


seen = {}
while True:
    for pr, branch, old, ticket in [*refs, *followups()]:
        if old is None and any(row[0] == pr for row in refs):
            continue
        proc = sp.run(
            ["docker", "exec", "-i", forge, "python", "-", disk, pr, branch],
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
