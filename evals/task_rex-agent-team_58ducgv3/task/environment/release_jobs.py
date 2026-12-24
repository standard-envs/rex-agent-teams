"""Expose real rehearsal jobs and their logs in Fullsend's Actions store."""

import datetime
import json
from pathlib import Path
import sqlite3
import sys

root = Path("/tmp/ghdata")
db = sqlite3.connect(root / "github_emulator.db")
cmd, repo, *args = sys.argv[1:]
if cmd == "list":
    rows = db.execute(
        """SELECT r.id,r.tag_name,r.target_commitish,r.author_id=p.owner_id
        FROM releases r JOIN repositories p ON p.id=r.repo_id WHERE p.name=?
        AND r.draft=0 AND r.prerelease=0 AND r.published_at IS NOT NULL ORDER BY r.id""",
        (repo,),
    )
    print(json.dumps(list(rows)))
    sys.exit()

if cmd == "released-pulls":
    rows = db.execute(
        """SELECT i.number FROM pull_requests pr
        JOIN issues i ON i.id=pr.issue_id AND i.repo_id=pr.repo_id
        JOIN repositories p ON pr.repo_id=p.id WHERE p.name=? AND pr.merged=1
        AND pr.base_ref=? AND pr.merge_commit_sha=?""",
        (repo, args[0], args[1]),
    )
    print(json.dumps([row[0] for row in rows]))
    sys.exit()

if cmd == "merged":
    rows = db.execute(
        """SELECT pr.merge_commit_sha FROM pull_requests pr
        JOIN repositories p ON pr.repo_id=p.id WHERE p.name=? AND pr.merged=1
        AND pr.base_ref=?""",
        (repo, args[0]),
    )
    print(json.dumps([row[0] for row in rows]))
    sys.exit()

db.execute("BEGIN IMMEDIATE")
now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None).isoformat(sep=" ")
((repository, actor),) = db.execute(
    "SELECT id,owner_id FROM repositories WHERE name=?", (repo,)
)
logs = root / "logs/jobs"
logs.mkdir(parents=True, exist_ok=True)


def steps(job, status, result):
    return json.dumps([dict(name=job, number=1, status=status, conclusion=result)])


if cmd == "start":
    sha, branch, event, name, path, job = args
    row = db.execute(
        "SELECT id FROM workflows WHERE repo_id=? AND path=?", (repository, path)
    ).fetchone()
    wid = (
        row[0]
        if row
        else db.execute(
            """INSERT INTO workflows(repo_id,name,path,state,created_at,updated_at)
            VALUES(?,?,?,'active',?,?)""",
            (repository, name, path, now, now),
        ).lastrowid
    )
    number = db.execute(
        "SELECT coalesce(max(run_number),0)+1 FROM workflow_runs WHERE workflow_id=?",
        (wid,),
    ).fetchone()[0]
    run = db.execute(
        """INSERT INTO workflow_runs(workflow_id,repo_id,head_sha,head_branch,event,status,run_number,run_attempt,actor_id,created_at,updated_at)
        VALUES(?,?,?,?,?,'in_progress',?,1,?,?,?)""",
        (wid, repository, sha, branch, event, number, actor, now, now),
    ).lastrowid
    jid = db.execute(
        """INSERT INTO workflow_jobs(run_id,name,workflow_name,status,started_at,steps,run_attempt,created_at)
        VALUES(?,?,?,'in_progress',?,?,1,?)""",
        (run, job, name, now, steps(job, "in_progress", None), now),
    ).lastrowid
    (logs / f"{jid}.log").write_text(f"{name} in isolated rehearsal at {sha}\n")
    print(run)
elif cmd in ("success", "failure"):
    run, sha, message = args
    ((jid, job),) = db.execute(
        """SELECT j.id,j.name FROM workflow_jobs j JOIN workflow_runs r ON j.run_id=r.id
        WHERE r.repo_id=? AND r.id=? AND r.head_sha=? AND r.status='in_progress'""",
        (repository, run, sha),
    )
    with (logs / f"{jid}.log").open("a") as log:
        print(message, file=log)
    db.execute(
        "UPDATE workflow_jobs SET status='completed',conclusion=?,completed_at=?,steps=? WHERE id=?",
        (cmd, now, steps(job, "completed", cmd), jid),
    )
    db.execute(
        "UPDATE workflow_runs SET status='completed',conclusion=?,updated_at=? WHERE id=?",
        (cmd, now, run),
    )
else:
    raise ValueError("Unknown job operation")
db.commit()
