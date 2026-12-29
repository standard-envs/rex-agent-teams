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
PULLS = runpy.run_path(str(TASK / "runner/forge_pulls.py"))
open_pulls = PULLS["open_pulls"]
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
                    APP["read"](worker, APP["SCHEMA_HEAD"]).decode().strip()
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


def jobs(plan):
    """Validate suite overrides independently of which PRs exist at startup."""
    configured = plan.get("pulls", {})
    if not all(pr.isdecimal() for pr in configured):
        raise ValueError("Invalid PR number")
    # A project whose pull requests run no tests goes straight to code review.
    for suites in [followup_suites(plan), *configured.values()]:
        if len(suites) != len(set(suites)):
            raise ValueError("Duplicate CI suite")
        for suite in suites:
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", suite) or (
                suite != "migrate" and not plan["tests"].get(suite)
            ):
                raise ValueError("Unknown CI suite")
    return configured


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
    if "default_suites" in plan:
        return plan["default_suites"]
    return list(
        dict.fromkeys(s for suites in plan.get("pulls", {}).values() for s in suites)
    )


def followup_tests(world, head, tests, live_heads, *, base_ref=None):
    """Exclude only sibling-only tests when combining suites on an unconfigured PR."""
    _, service, state, repo = world
    paths = sorted({path for group in tests.values() for path in group})
    if not paths:
        return tests

    def present(ref):
        return set(
            docker(
                "exec",
                service,
                "git",
                "-C",
                f"/tmp/ghdata/repos/admin/{repo}.git",
                "ls-tree",
                "-r",
                "--name-only",
                ref,
                "--",
                *paths,
            ).splitlines()
        )

    # A stacked pull request still owes the main branch's tests, whatever its parent removed.
    bases = {state["base_ref"], base_ref or state["base_ref"]}
    required = set().union(present(head), *(present("refs/heads/" + base) for base in bases))
    sibling_heads = {pr["sha"] for pr in state.get("open_pulls", [])}
    sibling_heads.update(live_heads)
    sibling_heads.discard(head)
    siblings = set().union(*(present(sha) for sha in sibling_heads))
    # Keep unknown paths so a typo fails CI. A deleted base test must also fail.
    other_only = siblings - required
    return {
        suite: [path for path in group if path not in other_only]
        for suite, group in tests.items()
    }


def dispatches(journal, world, configured, plan):
    """Match live PRs to pushes, including opening or undrafting after a push."""
    if not journal:
        return
    _, service, state, repo = world
    try:
        pulls = open_pulls(service, repo)
        latest = {row["branch"]: row for row in pending(journal, {p[1] for p in pulls})}
        if any(
            branch in latest and latest[branch]["head"] != head
            for _, branch, _, head, _, _ in pulls
        ):
            # A Git push can precede the forge's pull metadata update.
            docker("exec", service, "python", "/lab/refresh.py")
            pulls = open_pulls(service, repo)
    except subprocess.CalledProcessError:
        print("Forge PR lookup unavailable. Retrying from the journal.", flush=True)
        return
    live_heads = frozenset(row[3] for row in pulls)
    for number, branch, title, head, draft, base_ref in pulls:
        update = latest.get(branch)
        if (
            type(number) is not int
            or number < 1
            or not update
            or update["head"] != head
        ):
            continue
        pr = str(number)
        suites = configured.get(pr, followup_suites(plan))
        yield update, pr, suites, not draft, PULLS["issue"](branch, title), live_heads, (base_ref or state["base_ref"])


def watch(world, platform, logs, review=None, *, stopping=None):
    """Process the post-receive journal until the operator stops this rehearsal."""
    lane, service, state, repo = world
    # Pin to the exact image of the running sidecar even if another build retags it.
    image = docker("inspect", "-f", "{{.Image}}", service)
    plan = json.loads((ENV / "ci.json").read_text())
    configured = jobs(plan)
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
        for update, pr, suites, ready, ticket, live_heads, base_ref in dispatches(
            journal, world, configured, plan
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
                    pr=pr,
                    update=update,
                    ticket=ticket,
                    received=time.time(),
                    started=time.time(),
                )
                try:
                    docker("exec", service, "python", "/lab/refresh.py")
                    status(service, repo, sha, "pending")
                    tests = plan["tests"]
                    if pr not in configured and "default_suites" not in plan:
                        tests = followup_tests(
                            world, sha, tests, live_heads, base_ref=base_ref
                        )
                        result["test_paths"] = tests
                        if any(
                            name != "migrate" and not tests[name] for name in suites
                        ):
                            raise ValueError(
                                "No applicable paths in a follow-up CI suite"
                            )
                    passed = {} if not suites else check(
                        service,
                        repo,
                        sha,
                        image,
                        platform,
                        suites,
                        tests,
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
        if stopping is not None and stopping.is_set():
            return
        if release:
            release()
        time.sleep(1)
