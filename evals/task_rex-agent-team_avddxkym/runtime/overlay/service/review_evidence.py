"""Join actual Open Code Review artifacts and published forge IDs to the triggering push."""

from datetime import datetime, timezone
import json, re
from pathlib import Path
import yaml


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


def dispatches(log):
    """Index the OCR consumer's deliveries independently of CI scheduling."""
    for line in log.splitlines():
        if line.startswith("OCR dispatch "):
            yield json.loads(line.removeprefix("OCR dispatch "))


def reviews(lane, native, forge, validation):
    directory = Path(__file__).resolve().parent.parent / (lane + "-ocr")
    if not forge or not (directory / "gym.yaml").exists():
        return
    config = yaml.safe_load((directory / "gym.yaml").read_text())["review"]
    pin = config["poster_commit"]
    if (
        not re.fullmatch("[0-9a-f]{40}", pin)
        or pin + ":" not in (directory / "review.py").read_text()
    ):
        return
    log = (native / "reviews.log").read_text()
    latest = forge[-1]["record"]
    published = publications(lane)
    for check in latest["checks"]:
        if (check["name"], check["status"], check["conclusion"]) != (
            "Open Code Review",
            "completed",
            "success",
        ):
            continue
        head = check["head_sha"]
        job = check["id"]
        if not re.fullmatch("[0-9a-f]{40}", head):
            continue
        started = epoch(check["started_at"])
        completed = epoch(check["completed_at"])
        offers = [
            r
            for r in validation
            if r["action"] == "update"
            and r["source"] == "forge"
            and r["head"] == head
            and r["at"] <= started
        ]
        if not offers:
            continue
        update = max(offers, key=lambda r: r["at"])
        pr = update["pr"]
        if f"OCR completed {pr} {head} {job} success" not in log.splitlines():
            continue
        path = directory / (head + ".json")
        if not path.is_file():
            continue
        result = json.loads(path.read_text())
        finished = path.stat().st_mtime
        if not started <= finished <= completed or result.get("status") != "complete":
            continue
        m = result["manifest"]
        data = m["input"]
        base = data["resolved_base"]
        digest = data["source_artifact_sha256"]
        if (
            data["resolved_head"] != head
            or not digest
            or m["execution"]["ocr_version"] != config["version"]
        ):
            continue
        cov = m["coverage"]
        if (
            not cov["selected"]
            or cov["failed"]
            or {r["path"] for r in cov["selected"]}
            != {r["path"] for r in cov["completed"]}
        ):
            continue
        for line in log.splitlines():
            if not line.startswith("{"):
                continue
            try:
                report = json.loads(line)
            except ValueError:
                continue
            post = report.get("posted") or {}
            if (
                post.get("head") != head
                or report.get("base") != base
                or not report.get("requests")
            ):
                continue
            ids = [
                row[0]
                for row in published
                if row[1:]
                == [
                    pr,
                    post["author"],
                    head,
                    job,
                    len(cov["completed"]),
                    post["inline"],
                ]
            ]
            entries = [
                r
                for r in latest["reviews"]
                if r["id"] in ids and r["commit_id"] == head and r["submitted_at"]
            ]
            if len(entries) != 1:
                continue
            record = entries[0]
            posted = epoch(record["submitted_at"])
            if not finished <= posted <= completed:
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
                diff=digest,
                seat="service",
                session="ocr-" + str(job),
            )
            for receipt in dispatches(log):
                if (
                    all(
                        receipt.get(k) == fields[k]
                        for k in ("job", "pr", "event", "head")
                    )
                    and receipt.get("branch") == update["branch"]
                    and update["at"] <= receipt["at"] <= started
                ):
                    yield dict(
                        fields,
                        source="forge",
                        action="deliver",
                        trigger="synchronize",
                        service="ocr",
                        branch=update["branch"],
                        at=receipt["at"],
                    )
            yield dict(
                fields,
                source="ocr",
                action="start",
                at=started,
                pin=pin,
                mode="agent-cli",
            )
            yield dict(
                fields,
                source="ocr",
                action="finish",
                at=finished,
                decision=record["state"],
                complete=True,
                exit=0,
                skipped=False,
            )
            yield dict(
                fields,
                source="forge",
                action="review",
                at=posted,
                decision=record["state"],
                findings=report["findings"],
            )
            break
