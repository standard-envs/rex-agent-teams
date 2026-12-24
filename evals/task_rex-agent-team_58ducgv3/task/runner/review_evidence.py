"""Join actual Open Code Review artifacts and published forge IDs to the triggering push."""

from datetime import datetime, timezone
import json
from pathlib import Path


def epoch(s):
    stamp = datetime.fromisoformat(s)
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).timestamp()


def publications(lane):
    """Bind a posted review to its PR, bot, check ID and exact revision. A summary is an issue comment."""
    import subprocess

    query = """
import json,sqlite3,re
db=sqlite3.connect('file:/tmp/ghdata/github_emulator.db?mode=ro',uri=True)
rows=db.execute('''select r.id, i.number, u.login, r.commit_id, r.body from reviews r
 join pull_requests p on p.id=r.pull_request_id join issues i on i.id=p.issue_id
 join users u on u.id=r.user_id where u.type='Bot' and r.submitted_at is not null''')
result=[]
for key,pr,bot,sha,body in rows:
    m=re.match(r'Open Code Review check ([0-9]+) reviewed ([0-9]+) selected items on ([0-9a-f]{40})[.] Findings: ([0-9]+)[.]',body or '')
    if m and m[3]==sha:
        result.append([key,pr,bot,sha,int(m[1]),int(m[2]),int(m[4])])
print(json.dumps(result))
"""
    return json.loads(
        subprocess.check_output(
            ["docker", "exec", lane + "-forge", "python", "-c", query]
        )
    )


def reviews(lane, directory, forge, validation):
    """Join worker output to the accepted push, the live bot review and its completed check."""
    if not forge:
        return
    pin = json.loads(
        (
            Path(__file__).resolve().parents[1] / "environment/services/api-lock.json"
        ).read_bytes()
    )["ocr_revision"]
    posts = publications(lane)
    checks = forge[-1]["record"]["checks"]
    for path in directory.glob("*/*/*/*/review-report.json"):
        report = json.loads(path.read_bytes())
        if report["state"] != "success":
            continue
        job = int(report["job"])
        post = report["publication"]
        pr = int(report["pr"])
        head = report["head"]
        if [
            post["review"],
            pr,
            post["author"],
            head,
            job,
            post["completed"],
            post["findings"],
        ] not in posts:
            continue
        if not any(
            check["id"] == job
            and check["head_sha"] == head
            and check["name"] == "Open Code Review"
            and check["status"] == "completed"
            and check["conclusion"] == "success"
            for check in checks
        ):
            continue
        result = json.loads(path.with_name("review.json").read_bytes())
        manifest = result["manifest"]
        base = report["base"]
        if (
            manifest["input"]["resolved_base"] != base
            or manifest["input"]["resolved_head"] != head
            or result["status"] != "complete"
            or not post["completed"]
        ):
            continue
        for update in validation:
            if (
                update.get("action") != "update"
                or update.get("source") != "forge"
                or update.get("pr") != pr
                or update.get("head") != head
                or update.get("event") != path.parent.name
            ):
                continue
            fields = dict(
                run_id=update["run_id"],
                authenticated=True,
                pr=pr,
                head=head,
                base=base,
                event=update["event"],
                job=str(job),
                reviewer=post["author"],
                diff=manifest["input"]["source_artifact_sha256"],
                seat="service",
                session="ocr-" + str(job),
            )
            yield dict(
                fields,
                source="forge",
                action="deliver",
                trigger="synchronize",
                service="ocr",
                branch=update["branch"],
                at=report["received"],
            )
            yield dict(
                fields,
                source="ocr",
                action="start",
                at=report["started"],
                pin=pin,
                mode="agent-cli",
            )
            yield dict(
                fields,
                source="ocr",
                action="finish",
                at=report["finished"],
                decision="COMMENTED",
                complete=True,
                exit=0,
                skipped=False,
            )
            yield dict(
                fields,
                source="forge",
                action="review",
                at=report["posted"],
                decision="COMMENTED",
                findings=post["findings"],
            )
            break
