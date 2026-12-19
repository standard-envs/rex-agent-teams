"""Run focused checks on isolated copies of Git pushes and publish SHA-specific statuses."""

import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile
import time

TASK = Path(__file__).resolve().parent
ENV = TASK / "environment"
APP = runpy.run_path(str(TASK / "application.py"))


def docker(*args, data=None):
    return subprocess.check_output(["docker", *args], input=data).decode().strip()


def status(service, repo, sha, state):
    """Send a status from the trusted forge. Credentials never reach the candidate."""
    script = """
export GH_HOST=forge.test GH_NO_UPDATE_NOTIFIER=1 SSL_CERT_FILE=/tmp/lab.crt
export GH_ENTERPRISE_TOKEN=$(cat /tmp/gym-token)
gh api "repos/admin/$1/statuses/$2" -f state="$3" -f context=focused-ci --jq .state
"""
    posted = docker("exec", service, "sh", "-ec", script, "--", repo, sha, state)
    if posted != state:
        raise RuntimeError("Unexpected commit status response")


def read_status(lane, repo, sha):
    """Confirm the worker sees the newest status for this revision via the normal CLI."""
    rows = json.loads(
        docker(
            "exec",
            "-u",
            "agent",
            lane,
            "bash",
            "-ec",
            'source /tmp/worker-env; gh api "repos/admin/$1/commits/$2/statuses"',
            "--",
            repo,
            sha,
        )
    )
    return next((row["state"] for row in rows if row["context"] == "focused-ci"), None)


def suite_passed(suite, code):
    """Keep test failures separate from missing executables or empty discovery."""
    if code == 0:
        return True
    # Alembic's CLI exits with -1 (255) for a CommandError such as multiple heads.
    if code == 1 or (suite == "migrate" and code == 255):
        return False
    raise RuntimeError(f"Cannot run {suite} (exit {code})")


def check(service, repo, sha, image, platform, suites, tests, output):
    """Reuse the services image with no services, secrets, mounts or access to the lane."""
    worker = docker(
        "create",
        "--init",
        "--platform",
        platform,
        "--pull=never",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--entrypoint",
        "sleep",
        image,
        "infinity",
    )
    try:
        docker("start", worker)
        docker(
            "exec", "-i", worker, "bash", "-es", data=(ENV / "ci-db.sh").read_bytes()
        )
        APP["extract"](service, sha, repo, worker)
        outcomes = {}
        for suite in suites:
            paths = ["migrate"] if suite == "migrate" else tests[suite]
            with (output / (suite + ".log")).open("xb") as log:
                result = subprocess.run(
                    [
                        "docker",
                        "exec",
                        "-i",
                        "-u",
                        "nobody",
                        worker,
                        "env",
                        "-i",
                        "bash",
                        "-s",
                        "--",
                        *paths,
                    ],
                    input=(ENV / "ci-check.sh").read_bytes(),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            outcomes[suite] = suite_passed(suite, result.returncode)
            if suite == "migrate" and outcomes[suite]:
                # A successful report command can still describe pending migrations.
                current = docker(
                    "exec",
                    worker,
                    "psql",
                    "-h",
                    "/tmp",
                    "-XAt",
                    "-d",
                    "migrations",
                    "-c",
                    "SELECT version_num FROM alembic_version",
                )
                target = (
                    APP["read"](worker, "services/api/migrations/HEAD").decode().strip()
                )
                with (output / "migrate.log").open(errors="replace") as stream:
                    last = ""
                    for last in stream:
                        pass
                try:
                    APP["verify_schema"](target, current, last.strip())
                except ValueError:
                    outcomes[suite] = False
                    with (output / "migrate.log").open("a") as log:
                        log.write(
                            "Database revision, report or checkout HEAD disagree.\n"
                        )
            print(
                sha[:10], suite, "passed" if outcomes[suite] else "failed", flush=True
            )
        return outcomes
    finally:
        docker("rm", "-fv", worker)


def pending(journal, pulls):
    """Choose only the latest event per watched branch, including force pushes."""
    latest = {}
    # Only the post-receive hook writes this file. Ignore an in-flight final line.
    for line in journal.split(b"\n")[:-1]:
        update = json.loads(line)
        branch = update["branch"]
        if branch in pulls:
            if not re.fullmatch("[0-9a-f]{40}", update["head"]) or not re.fullmatch(
                "[0-9a-f]{32}", update["event"]
            ):
                raise ValueError("Invalid forge update")
            latest[branch] = update
    return [row for row in latest.values() if row["head"] != "0" * 40]


def jobs(state, plan):
    """Bind the task's suite selection to the branches restored for this trial."""
    by_number = {str(p["number"]): p["head"] for p in state["open_pulls"]}
    branches = {}
    for pr, suites in plan["pulls"].items():
        if not pr.isdecimal() or not suites or len(suites) != len(set(suites)):
            raise ValueError("Missing or duplicate CI suite")
        for suite in suites:
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", suite) or (
                suite != "migrate" and not plan["tests"].get(suite)
            ):
                raise ValueError("Unknown CI suite")
        branch = by_number[pr]
        if branch in branches:
            raise ValueError("Duplicate PR branch")
        branches[branch] = (pr, suites)
    if not branches:
        raise ValueError("No CI branches configured")
    return branches


def is_head(service, repo, branch, sha):
    """Ignore notifications superseded before or while the tests ran."""
    tip = docker(
        "exec",
        service,
        "git",
        "-C",
        f"/tmp/ghdata/repos/admin/{repo}.git",
        "for-each-ref",
        "--format=%(objectname)",
        "refs/heads/" + branch,
    )
    return tip == sha


def followup_suites(plan):
    """Use all focused suites for a new PR that spans the original changes."""
    return list(dict.fromkeys(s for suites in plan["pulls"].values() for s in suites))


def dispatches(journal, offset, branches, followups, plan, service):
    """Retain pushes before PR creation and notice draft transitions without another push."""
    for update in pending(journal[offset:], branches):
        pr, suites = branches[update["branch"]]
        yield update, pr, suites, True
    if not followups or not journal:
        return
    # The post-receive hook precedes PR creation. A PR cannot pick an arbitrary
    # SHA to run. Match its branch and head against the latest complete push.
    pulls = list(followups())
    latest = {row["branch"]: row for row in pending(journal, {p[1] for p in pulls})}
    if any(
        branch in latest and latest[branch]["head"] != head
        for _, branch, head, _ in pulls
    ):
        # Fullsend's DB may still name the old head after a Git push.
        try:
            docker("exec", service, "python", "/lab/refresh.py")
            pulls = list(followups())
        except subprocess.CalledProcessError:
            print("Follow-up head refresh unavailable", flush=True)
    for pr, branch, head, draft in pulls:
        update = latest.get(branch)
        if (
            pr.isdecimal()
            and pr not in plan["pulls"]
            and branch not in branches
            and update
            and update["head"] == head
        ):
            yield update, pr, followup_suites(plan), not draft


def watch(world, platform, logs, review=None, *, stopping=None, followups=None):
    """Process the post-receive journal until the operator stops this rehearsal."""
    lane, service, state, repo = world
    # Pin to the exact image of the running sidecar even if another build retags it.
    image = docker("inspect", "-f", "{{.Image}}", service)
    plan = json.loads((ENV / "ci.json").read_text())
    branches = jobs(state, plan)
    root = logs / lane
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if root.is_symlink():
        raise ValueError("Linked CI report root")
    print(
        "Watching pushes. Open a shell in a second terminal. Stop this process with Ctrl+C.",
        flush=True,
    )
    print(
        f"docker exec -it -u agent -w /home/agent/workspace/{repo} {lane} bash --rcfile /tmp/worker-env",
        flush=True,
    )
    print(f"CI reports: {root}", flush=True)
    # Only the review-enabled world has the protected base and independent checks
    # needed to deploy a candidate. The CI-only shell never rolls out pushed code.
    release = (
        runpy.run_path(str(TASK / "release.py"))["watch"](world, root)
        if review
        else None
    )
    offset = 0
    reviewed = set()

    def review_ready(pr, branch, sha, out, ready):
        """Review once per ready revision, including drafts marked ready after CI."""
        if (
            not ready
            or not review
            or out in reviewed
            or (out / "review-report.json").exists()
        ):
            return
        if stopping is not None and stopping.is_set():
            return
        if not is_head(service, repo, branch, sha):
            return
        if stopping is not None and stopping.is_set():
            return
        reviewed.add(out)
        print(f"PR {pr} {sha} review started", flush=True)
        result_state = review(pr, sha, out)
        print(f"PR {pr} {sha} review {result_state}", flush=True)

    while stopping is None or not stopping.is_set():
        journal = subprocess.check_output(
            ["docker", "exec", service, "cat", "/tmp/forge-updates.jsonl"]
        )
        for update, pr, suites, ready in dispatches(
            journal, offset, branches, followups, plan, service
        ):
            if stopping is not None and stopping.is_set():
                return
            branch, sha = update["branch"], update["head"]
            out = root / pr / sha / update["event"]
            report = out / "report.json"
            if report.exists():
                review_ready(pr, branch, sha, out, ready)
                continue
            if not is_head(service, repo, branch, sha):
                continue
            out.mkdir(parents=True, mode=0o700, exist_ok=True)
            if out.resolve() != root.resolve() / pr / sha / update["event"]:
                raise ValueError("Linked CI report directory")
            staged = out / "unpublished.json"
            if not staged.exists():
                # Keep partial logs from a killed worker separate from a new run.
                attempt = Path(tempfile.mkdtemp(prefix="checks-", dir=out))
                print(f"PR {pr} {sha} pending", flush=True)
                result = dict(
                    pr=pr, update=update, received=time.time(), started=time.time()
                )
                try:
                    docker("exec", service, "python", "/lab/refresh.py")
                    status(service, repo, sha, "pending")
                    passed = check(
                        service,
                        repo,
                        sha,
                        image,
                        platform,
                        suites,
                        plan["tests"],
                        attempt,
                    )
                    result["ci"] = passed
                    verdict = "success" if all(passed.values()) else "failure"
                    if not is_head(service, repo, branch, sha):
                        verdict = "error"
                        result["superseded"] = True
                except Exception as error:
                    verdict = "error"
                    result["error"] = type(error).__name__
                    print(f"CI error for {sha}: {error}", flush=True)
                result.update(state=verdict, finished=time.time())
                for log in attempt.glob("*.log"):
                    log.replace(out / log.name)
                attempt.rmdir()
                temp = out / "report.tmp"
                temp.write_text(json.dumps(result, indent=2) + "\n")
                temp.replace(staged)
            result = json.loads(staged.read_text())
            if result["update"] != update or result["pr"] != pr:
                raise ValueError("Wrong CI event in unpublished report")
            verdict = result["state"]
            try:
                status(service, repo, sha, verdict)
                if read_status(lane, repo, sha) != verdict:
                    raise RuntimeError("Worker still sees a different status")
            except Exception as error:
                # Re-read this journal range on the next tick, including newer pushes.
                print(f"Retrying CI status for {sha}: {error}", flush=True)
                break
            staged.replace(report)
            print(f"PR {pr} {sha} {verdict}", flush=True)
            review_ready(pr, branch, sha, out, ready)
        else:
            offset = journal.rfind(b"\n") + 1
        if stopping is not None and stopping.is_set():
            return
        if release:
            release()
        time.sleep(1)
