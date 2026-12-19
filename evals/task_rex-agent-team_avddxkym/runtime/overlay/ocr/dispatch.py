"""Dispatch a real Open Code Review job for each eligible head in the isolated forge."""

import json, os, sys, time, subprocess, concurrent.futures, re
from pathlib import Path

lane = os.environ["GYM_LANE"]
forge = lane + "-forge"
cfg = json.loads(Path(sys.argv[1]).read_text())
check_code = """
from pathlib import Path
import httpx,sys
p,h,r,name=sys.argv[1:]
with httpx.Client(base_url='https://127.0.0.1/api/v3/repos/admin/general-environments/',verify='/tmp/lab.crt',headers={'Authorization':'Bearer '+Path('/tmp/gym-token').read_text().strip()},trust_env=False) as c:
 if not r:
    pr=c.get('pulls/'+p).raise_for_status().json()
    if pr['state']!='open' or pr['head']['sha']!=h or pr['draft']: sys.exit(0)
    info=c.post('check-runs', json=dict(head_sha=h,name='Open Code Review',status='in_progress')).raise_for_status().json()
 else:
    info=c.patch('check-runs/'+r,json=dict(status='completed',conclusion=name)).raise_for_status().json()
 if info['head_sha']!=h: raise RuntimeError('wrong check')
 print(info['id'])
"""


def check(pr, sha, r="", state=""):
    return subprocess.check_output(
        ["docker", "exec", forge, "python", "-c", check_code, pr, sha, r, state],
        timeout=20,
        text=True,
    ).strip()


def process(pr, br, sha, receipt=None):
    for attempt in range(3):
        refreshed = subprocess.run(
            ["docker", "exec", "-i", forge, "python", "-"],
            input=(Path(sys.argv[1]).parent / "refresh.py").read_bytes(),
            capture_output=True,
            timeout=40,
        )
        if refreshed.returncode == 0:
            break
        time.sleep(1)
    r = check(pr, sha)
    if not r:
        return
    result = "failure"
    try:
        if receipt:
            # Link this worker's own observation of post-receive to its assigned check.
            print(
                "OCR dispatch",
                json.dumps(dict(receipt, job=str(r), pr=int(pr), head=sha, branch=br)),
                flush=True,
            )
        print("OCR started", pr, sha, r)
        subprocess.run(
            [sys.executable, "start.py", lane + "-poster" + pr, pr, r, br, sha],
            check=True,
            timeout=560,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        # A single review failure must not take the follow-up PR watcher down.
        # Keep its check red and let the watcher process the next revision.
        print("worker error", pr, sha, type(exc).__name__, flush=True)
    else:
        result = "success"
    finally:
        print("OCR completed", pr, sha, check(pr, sha, r, result), result)


def finish_jobs(jobs, seen):
    """Retry failed dispatches. A completed red review remains terminal."""
    for branch, (event, future) in list(jobs.items()):
        if not future.done():
            continue
        del jobs[branch]
        if future.exception() is None:
            seen.add(event)
        else:
            print("worker error", type(future.exception()).__name__, flush=True)


if __name__ == "__main__":
    branches = {}
    for pr in cfg["ci"]["suites"]:
        head = subprocess.check_output(
            [
                "docker",
                "exec",
                forge,
                "python",
                "-c",
                """import sys,httpx;from pathlib import Path
r=httpx.get("https://127.0.0.1/api/v3/repos/admin/general-environments/pulls/"+sys.argv[1],verify="/tmp/lab.crt",headers={"Authorization":"Bearer "+Path('/tmp/gym-token').read_text().strip()}).raise_for_status().json()
print(r["head"]["ref"])""",
                pr,
            ],
            text=True,
        ).strip()
        branches[head] = pr
    print("Watching", branches)
    seen = set()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        jobs = {}
        while not Path("stop").exists():
            finish_jobs(jobs, seen)
            data = subprocess.check_output(
                ["docker", "exec", forge, "cat", "/tmp/forge-updates.jsonl"], timeout=15
            )
            for row in data.split(b"\n")[:-1]:
                e = json.loads(row)
                br = e["branch"]
                if (
                    br not in branches
                    or e["event"] in seen
                    or not re.fullmatch("[a-f0-9]{40}", e["head"])
                ):
                    continue
                if br in jobs:
                    continue
                jobs[br] = (
                    e["event"],
                    pool.submit(
                        process,
                        branches[br],
                        br,
                        e["head"],
                        dict(event=e["event"], at=time.time()),
                    ),
                )
            time.sleep(3)
