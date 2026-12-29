"""Show one Deploy in the forge's Actions store: open it on its last job, then finish that job."""

import datetime
import json
from pathlib import Path
import sqlite3
import sys

command, repo, record = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
run, workflow, last = record["run"], record["workflow"], record["jobs"][-1]
root = Path("/tmp/ghdata")
logs = root / "logs/jobs"
db = sqlite3.connect(root / "github_emulator.db")
now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)


def text(moment):
    return moment.isoformat(sep=" ")


def steps(name, status, result):
    return json.dumps([dict(name=name, number=1, status=status, conclusion=result)])


def write_log(job, began):
    """A job's log exists once the job has ended, as on GitHub."""
    logs.mkdir(parents=True, exist_ok=True)
    with (logs / f"{job['id']}.log").open("x") as out:
        for offset, line in job["log"]:
            stamp = (began + datetime.timedelta(seconds=offset)).isoformat(timespec="microseconds")
            print(f"{stamp}Z {line}", file=out)


with db:
    if command == "open":
        began = now - datetime.timedelta(seconds=last["start"])
        ((repository, actor),) = db.execute("SELECT id,owner_id FROM repositories WHERE name=?", (repo,))
        # The forge registers a workflow file itself once anyone lists workflows.
        known = db.execute(
            "SELECT id FROM workflows WHERE repo_id=? AND path=?", (repository, workflow["path"])
        ).fetchone()
        if known:
            workflow["id"] = known[0]
        else:
            db.execute(
                """INSERT INTO workflows(id,repo_id,name,path,state,created_at,updated_at)
                VALUES(?,?,?,?,'active',?,?)""",
                (workflow["id"], repository, workflow["name"], workflow["path"], text(began), text(began)),
            )
        db.execute(
            """INSERT INTO workflow_runs(id,workflow_id,repo_id,head_sha,head_branch,event,status,run_number,
            run_attempt,actor_id,created_at,updated_at,trigger_payload)
            VALUES(?,?,?,?,?,?,'in_progress',?,1,?,?,?,?)""",
            (
                run["id"], workflow["id"], repository, run["head_sha"], run["head_branch"], run["event"],
                run["number"], actor, text(began), text(now),
                json.dumps(dict(head_commit=dict(message=run["title"]))),
            ),
        )
        for job in record["jobs"]:
            ended = job is not last
            db.execute(
                """INSERT INTO workflow_jobs(id,run_id,name,workflow_name,status,conclusion,started_at,completed_at,
                steps,run_attempt,created_at) VALUES(?,?,?,?,?,?,?,?,?,1,?)""",
                (
                    job["id"], run["id"], job["name"], workflow["name"],
                    "completed" if ended else "in_progress", "success" if ended else None,
                    text(began + datetime.timedelta(seconds=job["start"])),
                    text(began + datetime.timedelta(seconds=job["end"])) if ended else None,
                    steps(job["name"], "completed" if ended else "in_progress", "success" if ended else None),
                    text(began + datetime.timedelta(seconds=job["start"])),
                ),
            )
            if ended:
                write_log(job, began)
    elif command == "finish":
        ((began,),) = db.execute(
            "SELECT created_at FROM workflow_runs WHERE id=? AND status='in_progress'", (run["id"],)
        )
        write_log(last, datetime.datetime.fromisoformat(began))
        db.execute(
            "UPDATE workflow_jobs SET status='completed',conclusion='success',completed_at=?,steps=? WHERE id=?",
            (text(now), steps(last["name"], "completed", "success"), last["id"]),
        )
        db.execute(
            "UPDATE workflow_runs SET status='completed',conclusion='success',updated_at=? WHERE id=?",
            (text(now), run["id"]),
        )
    else:
        raise ValueError("Unknown deploy operation")
