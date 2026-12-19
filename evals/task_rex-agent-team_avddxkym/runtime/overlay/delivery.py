"""Watch only local merged heads. A release must still come from a participant."""

import os, subprocess as sp, sys, json, re, time
from pathlib import Path


def scheduled(start, now, minute):
    """Keep an hourly UTC tick due through builds and retries of the observed head."""
    return (now // 60 - minute) // 60 * 60 + minute >= start // 60


def main():
    """Recheck the current merge and the forge build record after each attempt."""
    import yaml

    root = Path(__file__).parent
    lane = os.environ["GYM_LANE"]
    assert re.fullmatch("th_task-[a-z0-9]+-env-[0-9a-f]+_lane", lane)
    forge = lane + "-forge"
    folder = Path(sys.argv[1])
    query = """import sqlite3,subprocess,json
db=sqlite3.connect('file:/tmp/ghdata/github_emulator.db?mode=ro',uri=True)
repo,disk=db.execute('select id,disk_path from repositories where name=?',('general-environments',)).fetchone()
def git(*args):return subprocess.check_output(['git','-C',disk,*args],text=True).strip()
main=git('rev-parse','refs/heads/main')
matches=list(db.execute('select i.number, p.head_sha,p.base_sha from pull_requests p join issues i on i.id=p.issue_id where p.repo_id=? and p.merged=1 and p.merge_commit_sha=?',(repo,main)))
if matches:
 ((number,head,base),)=matches
 assert git('rev-parse',main+'^')==base
 assert git('rev-parse',main+'^{tree}')==git('rev-parse',head+'^{tree}')
history=db.execute("select tag_name,id from releases where repo_id=? and target_commitish=? and author_id=(select owner_id from repositories where id=?) and draft=0 and prerelease=0 and published_at is not null order by id desc",(repo,main,repo)).fetchall()
released=max((idx for tag,idx in history if git("rev-parse","--verify","--end-of-options","refs/tags/"+tag)==main),default=0)
built=db.execute("select count(*) from workflow_runs r join workflows w on r.workflow_id=w.id where w.name='Build images' and r.head_sha=? and r.conclusion='success'",(main,)).fetchone()[0]
print(json.dumps([main,matches,released,built]))"""
    config = json.loads((root / "live/operator.json").read_text())
    path = config["advance"]["base"] + ":.github/workflows/migrate-database.yml"
    workflow = yaml.safe_load(
        sp.check_output(
            [
                "docker",
                "exec",
                forge,
                "git",
                "-C",
                "/tmp/ghdata/repos/admin/general-environments.git",
                "show",
                path,
            ]
        )
    )
    cron = (workflow.get("on") or workflow[True])["schedule"][0]["cron"]
    minute = int(re.fullmatch(r"([0-5]?\d) \* \* \* \*", cron)[1])
    cutoff = json.loads((root / "history/release.json").read_text())["id"]
    print("Local scheduler UTC", cron, flush=True)
    first_seen = {}
    deployed = set()
    while not (root / (lane + "-ocr") / "stop").exists():
        result = sp.run(
            ["docker", "exec", forge, "python", "-c", query],
            capture_output=True,
            timeout=15,
            text=True,
        )
        if result.returncode:
            print("Could not verify head", result.stderr[:110], flush=True)
            time.sleep(5)
            continue
        sha, matched, released, built = json.loads(result.stdout)
        if not matched:
            first_seen.clear()
        elif sha not in first_seen:
            first_seen = {sha: time.time()}
        if matched and not built:
            print("Observed merge", matched, sha, flush=True)
            sp.run(
                ["docker", "exec", "-i", forge, "python", "-"],
                input=(root / "live/refresh.py").read_bytes(),
                capture_output=True,
                timeout=40,
            )
            with (folder / (sha + "-build.log")).open("ab") as out:
                proc = sp.run(
                    [sys.executable, "-u", str(root / "ship.py"), sha],
                    env={**os.environ, "GYM_PHASE": "build"},
                    stdout=out,
                    stderr=sp.STDOUT,
                )
                print("Build", sha, proc.returncode, flush=True)
            time.sleep(4)
            continue
        mode = (
            "release"
            if released > cutoff
            else (
                "schedule"
                if matched and scheduled(first_seen[sha], time.time(), minute)
                else None
            )
        )
        if mode and built and matched and sha not in deployed:
            image = sp.check_output(
                [
                    "docker",
                    "image",
                    "inspect",
                    "-f",
                    "{{.Id}}",
                    "tts-gym:" + lane + "-" + sha,
                ],
                text=True,
            ).strip()
            print("Dispatch", mode, sha, image, flush=True)
            with (folder / (sha + "-delivery.log")).open("ab") as out:
                proc = sp.run(
                    [sys.executable, "-u", str(root / "ship.py"), sha],
                    env={
                        **os.environ,
                        "GYM_PHASE": mode,
                        "GYM_RELEASE_CUTOFF": str(cutoff),
                        "GYM_BUILT": image,
                    },
                    stdout=out,
                    stderr=sp.STDOUT,
                )
                print("Delivery exit", proc.returncode, sha, flush=True)
                if proc.returncode == 0:
                    deployed.add(sha)
        time.sleep(4)


if __name__ == "__main__":
    main()
