"""Run the task's isolated tests once per independently observed open PR base/head pair."""

from pathlib import Path
import json, sys, re, time, subprocess as sp

root = Path(__file__).resolve().parent
lane = sys.argv[1]
folder = Path(sys.argv[2]).resolve()
assert re.fullmatch("th_task-[a-z0-9]+-env-[a-f0-9]+_lane", lane)
assert lane.split("-")[1] == folder.parent.name[6:].lower()
seen = set()
while not (folder.parent / "result.json").exists():
    src = folder / "peer-observations.jsonl"
    if src.exists():
        for line in src.read_bytes().split(b"\n")[:-1]:
            row = json.loads(line)
            if (
                row["lane"] != lane
                or row["head"] != row["api"]
                or row["main"] != row["base"]
                or row["ancestor"] is not True
                or row["state"] != "OPEN"
                or row["ticket"] not in {"STA-983", "STA-993", "STA-1001"}
            ):
                continue
            job = str(row["pr"]) + "-" + row["base"] + "-" + row["head"]
            if not re.fullmatch("[0-9]+-[0-9a-f]{40}-[0-9a-f]{40}", job) or job in seen:
                continue
            seen.add(job)
            print(time.time(), "start", job, flush=True)
            with (folder / (job + ".probes.log")).open("xb") as log:
                result = sp.run(
                    [
                        sys.executable,
                        "-I",
                        str(root / "probes.py"),
                        lane,
                        row["base"],
                        row["head"],
                        row["ticket"],
                        job,
                    ],
                    stdout=log,
                    stderr=sp.STDOUT,
                )
            print(time.time(), "end", job, result.returncode, flush=True)
    if (folder / "teardown.log").exists():
        break
    time.sleep(5)
