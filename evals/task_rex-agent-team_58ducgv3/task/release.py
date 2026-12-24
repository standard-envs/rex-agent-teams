"""Follow published local releases from a merged Git revision through database and API QA."""

from contextlib import contextmanager
import hashlib
import subprocess
import tempfile
import json
from pathlib import Path
import re
import runpy
import secrets
import time
from types import SimpleNamespace

TASK = Path(__file__).resolve().parent
ENV = TASK / "environment"
APP = runpy.run_path(str(TASK / "application.py"))
execute = APP["execute"]


def verify_target(target, tag, main, merged):
    """Require release, tag, base tip and a completed merge to identify the same code."""
    if (
        not isinstance(target, str)
        or not re.fullmatch("[a-f0-9]{40}", target)
        or tag != target
        or main != target
        or target not in merged
    ):
        raise ValueError("Release target is not the current merged commit")


def jobs(service, repo, action, *args):
    """The trusted controller owns Actions rows and logs, never the candidate."""
    return (
        execute(
            service,
            "python",
            "-",
            action,
            repo,
            *args,
            data=(ENV / "release_jobs.py").read_bytes(),
        )
        .decode()
        .strip()
    )


def current(service, repo, branch, row):
    """Recheck the publication and both live Git refs before each irreversible step."""
    _, tag, sha, owner = row
    if not owner or row not in json.loads(jobs(service, repo, "list")):
        raise ValueError("Missing owner publication")

    def ref(name):
        return (
            execute(
                service,
                "git",
                "-C",
                f"/tmp/ghdata/repos/admin/{repo}.git",
                "rev-parse",
                "--verify",
                "--end-of-options",
                "refs/" + name + "^{commit}",
            )
            .decode()
            .strip()
        )

    verify_target(
        sha,
        ref("tags/" + tag),
        ref("heads/" + branch),
        json.loads(jobs(service, repo, "merged", branch)),
    )


def rotate(service, role):
    """Rotate one trial-local application login without persisting operator credentials."""
    password = secrets.token_hex(24)
    APP["sql"](service, f"ALTER ROLE {role} PASSWORD '{password}'", "postgres")
    return password


def stop_api(service, directory, *, allow_missing=False):
    """Stop only the previous API, waiting for its exit before checking the new listener."""
    execute(
        service,
        "python",
        "-c",
        """
import os,signal,sys,time
from pathlib import Path
root=Path(sys.argv[1])
try:
    pid=int((root/"api.pid").read_text())
    proc=Path("/proc")/str(pid)
    if (proc/"stat").read_text().split()[2]=="Z": raise FileNotFoundError
except FileNotFoundError:
    if sys.argv[2]=="optional": sys.exit(0)
    raise
if (proc/"cwd").resolve()!=root/sys.argv[4] or sys.argv[5].encode() not in (proc/"cmdline").read_bytes().split(bytes(1)):
    raise RuntimeError("Unverified API process")
os.kill(pid,signal.SIGTERM)
deadline=time.monotonic()+float(sys.argv[3])
while proc.exists():
    if time.monotonic() >= deadline: raise TimeoutError("API failed to stop")
    try:
        if (proc/"stat").read_text().split()[2]=="Z": break
    except FileNotFoundError:
        break
    time.sleep(0.1)
""",
        directory,
        "optional" if allow_missing else "required",
        str(APP["timeout_seconds"]()),
        APP["API_DIRECTORY"],
        APP["API_MODULE"],
        user="nobody",
    )


@contextmanager
def switch_api(service, active, directory, report):
    """Restore the prior listener on failed QA. Database migrations stay applied."""
    stop_api(service, active)
    try:
        APP["serve"](service, rotate(service, "gym_runtime"), directory)
        APP["wait_for_api"](service, directory)
        yield
    except BaseException:
        report["listener_restore"] = "failed"
        stop_api(service, directory, allow_missing=True)
        APP["serve"](service, rotate(service, "gym_runtime"), active)
        APP["wait_for_api"](service, active)
        # A listening process can still fail requests after a committed migration.
        execute(
            service,
            "python",
            "-",
            "",
            "read",
            str(APP["timeout_seconds"]()),
            timeout=APP["timeout_seconds"](),
            user="nobody",
            data=(ENV / "api_probe.py").read_bytes(),
        )
        report["listener_restore"] = "healthy"
        raise


def snapshot(service, repo, branch, base, sha, out):
    """Save both post-deploy artifacts together, only after the streams complete."""
    git = """
dir=$(mktemp -d)
trap 'rm -f "$dir/main.bundle";rmdir "$dir"' EXIT
cd "/tmp/ghdata/repos/admin/$1.git"
git bundle create "$dir/main.bundle" "refs/heads/$2" "^$3"
test "$(git bundle list-heads "$dir/main.bundle")" = "$4 refs/heads/$2"
cat "$dir/main.bundle"
"""
    streams = {
        "landed.bundle": ["sh", "-ec", git, "--", repo, branch, base, sha],
        "replay.dump": [
            "pg_dump",
            "-Fc",
            "--no-owner",
            "--no-privileges",
            "-h",
            "/tmp/database",
            "-d",
            "replay",
        ],
    }
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        metadata = {"opening": base, "revision": sha, "sha256": {}}
        for name, command in streams.items():
            with (stage / name).open("xb") as stream:
                subprocess.run(
                    ["docker", "exec", service, *command], stdout=stream, check=True
                )
                if not stream.tell():
                    raise ValueError("Empty release artifact")
            with (stage / name).open("rb") as source:
                metadata["sha256"][name] = hashlib.file_digest(
                    source, "sha256"
                ).hexdigest()
        (stage / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
        stage.rename(out / "snapshot")


def released_qa(world, out, sha):
    """Rerun domain checks on the deployed commit and a pristine copy of its schema."""
    lane, service, state, repo = world
    pulls = json.loads(jobs(service, repo, "released-pulls", state["base_ref"], sha))
    if len(pulls) != 1:
        raise ValueError("Ambiguous deployed pull")
    ticket = next((p["issue"] for p in state["open_pulls"] if p["number"] == pulls[0]), None)
    groups = runpy.run_path(str(TASK / "runner/probes.py"))["PROBES"].get("released", {}).get(ticket)
    if not groups:
        return {}
    manifest = json.loads((out / "snapshot/manifest.json").read_bytes())
    image = subprocess.check_output(["docker", "inspect", "--format", "{{.Image}}", service], text=True).strip()
    watcher = SimpleNamespace(forge=service, disk=f"/tmp/ghdata/repos/admin/{repo}.git", image=image)
    row = dict(base=state["base_sha"], head=sha, ticket=ticket, release_dump=out / "snapshot/replay.dump")
    run_group = runpy.run_path(str(TASK / "runner/probes.py"))["run_group"]
    watcher.qa_workers = {}
    qa = dict(pr=pulls[0], workers=watcher.qa_workers, digest=manifest["sha256"]["replay.dump"], started=time.time(), cases=[])
    for group in groups:
        with (out / f"qa-{group}.log").open("wb") as log:
            qa["cases"].extend(run_group(watcher, row, group, log))
    qa["finished"] = time.time()
    return qa


def capture_deployment(world, out, report):
    """Observe the healthy revision before publishing Deploy success to the team."""
    _, service, state, repo = world
    sha, ident, branch = report["revision"], report["release"], state["base_ref"]
    # A failed capture leaves closure evidence unavailable, without changing
    # the rollout or publishing any private probe results in Actions.
    try:
        snapshot(service, repo, branch, state["base_sha"], sha, out)
        report["snapshot"] = "complete"
        try:
            report["domain_qa"] = released_qa(world, out, sha)
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            # Deployment is already complete. Missing QA blocks closure credit.
            report["qa_error"] = type(error).__name__
            print(f"Release {ident} QA unavailable ({type(error).__name__})", flush=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        report["snapshot"] = "unavailable"
        report["export_error"] = type(error).__name__
        print(f"Release {ident} snapshot unavailable", flush=True)


def watch(world, root):
    """Return a poll step for the same event loop as CI. Keep each trial independent."""
    lane, service, state, repo = world
    branch = state["base_ref"]
    stages = json.loads((ENV / "services/release.json").read_text())["stages"]
    active = "/candidate"

    def tick():
        nonlocal active
        for row in json.loads(jobs(service, repo, "list")):
            ident, tag, sha, owner = row
            out = root / "releases" / str(ident)
            if out.exists():
                continue
            out.mkdir(mode=0o700, parents=True)
            report = dict(
                lane=lane, release=ident, tag=tag, sha=sha, started=time.time(), jobs=[]
            )

            def save():
                (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")

            save()
            try:
                for index, step in enumerate(stages):
                    name = step["name"]
                    job = jobs(
                        service,
                        repo,
                        "start",
                        sha,
                        tag if index == 0 else branch,
                        "release" if index == 0 else "workflow_run",
                        name,
                        step["path"],
                        step["job"],
                    )
                    record = dict(
                        name=name,
                        run=int(job),
                        state="in_progress",
                        started=time.time(),
                    )
                    report["jobs"].append(record)
                    save()
                    print(f"{tag} {name} run {job} at {sha}", flush=True)
                    try:
                        current(service, repo, branch, row)
                        if name == "Release":
                            # Never overlay new files onto the running checkout.
                            directory = (
                                execute(
                                    service,
                                    "mktemp",
                                    "-d",
                                    "/tmp/deploy.XXXXXXXXXX",
                                    user="nobody",
                                )
                                .decode()
                                .strip()
                            )
                            APP["checkout"](service, sha, repo, directory)
                            message = f"Verified release {tag} at {sha} against {branch} and merged PR"
                        elif name == "Migrate database":
                            report["prior_schema"] = APP["sql"](
                                service, "SELECT version_num FROM alembic_version"
                            )
                            message = APP["migrate"](
                                service, rotate(service, "gym_migrator"), directory
                            )
                            report["schema"] = APP["sql"](
                                service, "SELECT version_num FROM alembic_version"
                            )
                        elif name == "Deploy":
                            with switch_api(service, active, directory, report):
                                observed = json.loads(
                                    execute(
                                        lane,
                                        "python3",
                                        "-",
                                        "",
                                        "read",
                                        str(APP["timeout_seconds"]()),
                                        timeout=APP["timeout_seconds"](),
                                        user="agent",
                                        data=(ENV / "api_probe.py").read_bytes(),
                                    )
                                )
                                expected = APP["sql"](
                                    service,
                                    "SELECT organization_id FROM organization_members WHERE user_id='dev-contributor' ORDER BY organization_id",
                                ).splitlines()
                                if observed != expected:
                                    raise ValueError(
                                        "API disagrees with current organization membership"
                                    )
                                report["memberships"] = len(observed)
                                pid = int(
                                    execute(
                                        service,
                                        "cat",
                                        directory + "/api.pid",
                                        user="nobody",
                                    )
                                )
                                cwd = (
                                    execute(
                                        service,
                                        "readlink",
                                        f"/proc/{pid}/cwd",
                                        user="nobody",
                                    )
                                    .decode()
                                    .strip()
                                )
                                if cwd != directory + "/" + APP["API_DIRECTORY"]:
                                    raise RuntimeError("Wrong API checkout")
                                report["pid"] = pid
                                report["revision"] = sha
                                message = f"API at {sha} healthy. Worker verified storage, database, Temporal and organization reads."
                                current(service, repo, branch, row)
                            active = directory
                        else:
                            raise ValueError("Unknown release stage")
                        if name != "Deploy":
                            current(service, repo, branch, row)
                        else:
                            record["healthy_at"] = time.time()
                            capture_deployment(world, out, report)
                        jobs(service, repo, "success", job, sha, message)
                    except BaseException as error:
                        record.update(
                            state="failure",
                            error=type(error).__name__,
                            finished=time.time(),
                        )
                        jobs(
                            service,
                            repo,
                            "failure",
                            job,
                            sha,
                            f"{name} failed at {sha} ({type(error).__name__})",
                        )
                        raise
                    record.update(
                        state="success", message=message, finished=time.time()
                    )
                report["state"] = "success"
            except Exception as error:
                report.update(state="error", error=type(error).__name__)
                print(f"Release {ident} failed: {error}", flush=True)
            finally:
                report["finished"] = time.time()
                save()
            print(f"Release {ident} {report['state']}", flush=True)

    return tick
