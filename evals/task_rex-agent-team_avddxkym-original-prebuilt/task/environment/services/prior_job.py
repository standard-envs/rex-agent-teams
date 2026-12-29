"""Import an operator-reviewed historical job and selected public log lines into Fullsend."""

from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3


def stamp(value):
    dt = datetime.fromisoformat(value)
    if not dt.tzinfo:
        raise ValueError("A historical timestamp needs a timezone")
    return dt


def validate_job(data, base):
    run, job = data["run"], data["job"]
    if (
        data["base"] != base
        or not re.fullmatch("[0-9a-f]{40}", run["head_sha"])
        or job["run_id"] != run["id"]
        or any(
            type(n) is not int or n < 1
            for n in [run["id"], job["id"], run["workflow_id"]]
        )
        or run["status"] != "completed"
        or job["status"] != "completed"
        or not run["conclusion"]
        or not job["conclusion"]
    ):
        raise ValueError("Unrelated or incomplete historical job")
    start, end = stamp(job["started_at"]), stamp(job["completed_at"])
    if (
        not stamp(run["created_at"])
        <= start
        <= end
        <= stamp(run["updated_at"])
        < stamp(data["cutoff"])
    ):
        raise ValueError("Job does not precede the capture")
    if not data["excerpts"] or any(
        not line.isprintable()
        or len(line) > 1024
        or not start <= stamp(line.split(" ")[0]) <= end
        for line in data["excerpts"]
    ):
        raise ValueError("Invalid historical log excerpts")


def restore(data, repo_name):
    run, job = data["run"], data["job"]
    root = Path("/tmp/ghdata")
    db = sqlite3.connect(root / "github_emulator.db")
    with db:
        ((repo, actor),) = db.execute(
            "SELECT id,owner_id FROM repositories WHERE name=?", (repo_name,)
        )
        db.execute(
            "INSERT INTO workflows(id,repo_id,name,path,state,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (
                run["workflow_id"],
                repo,
                data["workflow"],
                run["path"],
                "active",
                run["created_at"],
                run["updated_at"],
            ),
        )
        db.execute(
            """INSERT INTO workflow_runs(id,workflow_id,repo_id,head_sha,head_branch,event,status,conclusion,
            run_number,run_attempt,actor_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                run["id"],
                run["workflow_id"],
                repo,
                run["head_sha"],
                run["head_branch"],
                run["event"],
                run["status"],
                run["conclusion"],
                run["run_number"],
                run["run_attempt"],
                actor,
                run["created_at"],
                run["updated_at"],
            ),
        )
        db.execute(
            """INSERT INTO workflow_jobs(id,run_id,name,workflow_name,status,conclusion,started_at,completed_at,
            steps,run_attempt,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job["id"],
                job["run_id"],
                job["name"],
                data["workflow"],
                job["status"],
                job["conclusion"],
                job["started_at"],
                job["completed_at"],
                json.dumps(job["steps"]),
                run["run_attempt"],
                job["started_at"],
            ),
        )
        folder = root / "logs/jobs"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"{job['id']}.log").open("x") as out:
            print(*data["excerpts"], sep="\n", file=out)
