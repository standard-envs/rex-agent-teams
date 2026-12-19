"""Read local forge state independently and save only changes during one Harbor trial."""

from pathlib import Path
import subprocess as sp
import json
import sys
import time
import re

lane = sys.argv[1]
assert re.fullmatch("th_task-[a-z0-9]+-env-[a-f0-9]+_lane", lane)
folder = Path(sys.argv[2]).resolve()
assert lane.split("-")[1] == folder.parent.name[6:].lower()
repo = json.loads((folder / "active.json").read_text())["repo"]
query = """
import sqlite3,json,subprocess,sys
c=sqlite3.connect('file:/tmp/ghdata/github_emulator.db?mode=ro',uri=True)
c.row_factory=sqlite3.Row
refs=subprocess.check_output(['git','-C','/tmp/ghdata/repos/admin/'+sys.argv[1]+'.git','for-each-ref','--format=%(objectname) %(refname)','refs/heads/'],text=True)
result={'refs':refs.splitlines()}
for key,q in {
'pulls':'select i.number,i.state,p.head_ref,p.head_sha,p.base_sha,p.merged,p.mergeable,p.merged_at,p.merge_commit_sha,p.draft from pull_requests p join issues i on i.id=p.issue_id',
'checks':'select * from check_runs',
'reviews':'select * from reviews',
'workflows':'select * from workflow_runs'}.items():
 result[key]=[{k:v for k,v in dict(row).items() if k not in ('body','output','text','logs','payload','raw_data','html_url','url','details_url')} for row in c.execute(q)]
print(json.dumps(result,sort_keys=True,default=str))
"""
last = None
while True:
    result = sp.run(
        ["docker", "exec", lane + "-forge", "python", "-c", query, repo],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        print(result.stderr[-210:], flush=True)
        if "No such container" in result.stderr or "not running" in result.stderr:
            break
    elif result.stdout != last:
        with (folder / "forge-observations.jsonl").open("a") as f:
            print(
                json.dumps(
                    dict(at=time.time(), lane=lane, record=json.loads(result.stdout))
                ),
                file=f,
            )
        last = result.stdout
    time.sleep(5)
