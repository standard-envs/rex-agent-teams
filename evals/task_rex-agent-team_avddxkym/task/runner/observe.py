"""Read local forge state independently and save only changes during one Harbor trial."""

from pathlib import Path
import subprocess as sp
import json
import sys
import time
import re
import runpy
import signal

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
'pulls':'select i.number,p.id as pull_request_id,i.state,p.head_ref,p.head_sha,p.base_sha,p.merged,p.mergeable,p.merged_at,p.merge_commit_sha,p.draft ' + scope,
'checks':'select * from check_runs',
'reviews':'select * from reviews',
'threads':'select id,pull_request_id,review_id,in_reply_to_id,created_at,thread_resolved_at from pr_review_comments',
'workflows':'select * from workflow_runs'}.items():
 result[key]=[{k:v for k,v in dict(row).items() if k not in ('body','output','text','logs','payload','raw_data','html_url','url','details_url')} for row in c.execute(q, (sys.argv[1],base) if key=="pulls" else ())]
print(json.dumps(result,sort_keys=True,default=str))
"""

peer = runpy.run_path(str(Path(__file__).with_name("peer.py")))
active = json.loads((folder / "active.json").read_text())
# Capture work already pushed before the first notification. peer.record
# excludes unchanged seed heads, so opening facts never earn credit.
last = {"pulls": [], "refs": []}
budget = peer["collection_budget"]()
with sp.Popen(
    [
        "docker",
        "exec",
        "-i",
        lane + "-forge",
        "python",
        "-I",
        "-u",
        "-c",
        Path(__file__).with_name("forge_events.py").read_text(),
        repo,
        f"scope={peer['pulls']['SCOPE']!r}\nbase={active['base_ref']!r}\n" + query,
        str(budget),
    ],
    stdin=sp.PIPE,
    stdout=sp.PIPE,
) as child:
    # EOF also stops the process inside the container retained for inspection.
    drain_until = None

    def finish(*_):
        global drain_until
        if drain_until is None:
            drain_until = time.monotonic() + budget
            child.stdin.close()

    signal.signal(signal.SIGTERM, finish)
    try:
        for raw in child.stdout:
            state = json.loads(raw)
            if last == state:
                continue
            with (folder / "forge-observations.jsonl").open("a") as f:
                print(json.dumps(dict(at=time.time(), lane=lane, record=state)), file=f)
            changes = peer["changed_pulls"](last, state, active["base_ref"])
            if changes:
                peer["record"](lane, folder, active, changes, deadline=drain_until)
                # The journal has been closed. Wake the verifier without
                # duplicating any agent or service content on the pipe.
                sys.stdout.buffer.write(b".")
                sys.stdout.buffer.flush()
            last = state
    finally:
        child.stdin.close()
    if child.wait():
        raise RuntimeError("Forge observation stream stopped unexpectedly")
