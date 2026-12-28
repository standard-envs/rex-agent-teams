"""Start the isolated Rex opening, probe it as the worker and remove this trial only."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
import runpy
import secrets
import subprocess
import tarfile
import time
import tomllib

TASK = Path(__file__).resolve().parent
ENV = TASK / "environment"
API = runpy.run_path(str(TASK / "application.py"))


def members(task):
    """The tracker identities and the roster check use the same Harbor task."""
    team = tomllib.loads((task / "task.toml").read_text())["metadata"]["team"]
    return [row["name"] for row in team["members"]]


def restore_history(target, expected, folder):
    """The history as one file. Git-sized parts are joined in the run's own folder: a run
    never changes its task, whose digest says which version ran."""
    if target.exists() or target.is_symlink():
        return target
    parts = sorted(target.parent.glob(target.name + ".[0-9][0-9][0-9]"))
    if not parts:
        raise ValueError(f"Missing starting input: {target.name}")
    joined = folder / target.name
    with joined.open("xb+") as whole:
        for part in parts:
            if part.is_symlink() or not part.is_file():
                raise ValueError(f"Invalid history part: {part.name}")
            with part.open("rb") as stream:
                shutil.copyfileobj(stream, whole)
        whole.seek(0)
        if hashlib.file_digest(whole, "sha256").hexdigest() != expected:
            raise ValueError(f"Incomplete or changed {target.name} parts")
    return joined


def validate(root, folder):
    """Check the packaged bytes before creating containers or exposing credentials.

    Returns the files a trial starts from. *folder* is the run's own and outlives them."""
    paths = []
    seed = root / "initial_state"
    manifest = json.loads((root / "opening.json").read_text())
    required = {
        "board.json",
        "history.pack",
        "initial-state.json",
        "manifest.json",
        "shallow",
    }
    # A capture may also hold a job that ran before the opening, and ticket attachments.
    optional = {
        name
        for name in manifest
        if name in ("prior-job.json", "application.dump") or name.endswith(".bundle")
    }
    if unexpected := required ^ (manifest.keys() - optional):
        raise ValueError(
            f"Unexpected or missing opening inputs: {sorted(unexpected)}"
        )
    if seed.is_symlink() or not seed.is_dir():
        raise ValueError("Missing or linked initial_state directory")
    history = restore_history(seed / "history.pack", manifest["history.pack"], folder)
    for name, digest in manifest.items():
        path = history if name == "history.pack" else seed / name
        if (
            Path(name).name != name
            or seed.is_symlink()
            or path.is_symlink()
            or not path.is_file()
        ):
            raise ValueError(f"Missing or linked starting input: {name}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                # Compression may differ after a fresh fetch. Only the pinned
                # object inventory can substitute for the original byte digest.
                if name != "history.pack" or not runpy.run_path(
                    str(TASK / "bootstrap.py")
                )["check_pack"](
                    path, json.loads((root / "sources.json").read_text())["objects"]
                ):
                    raise ValueError(f"Changed starting input: {name}")
        paths.append(path)
    return paths


def inject(service, paths):
    """Stream only the verified opening to the stopped sidecar, without a host mount."""
    with subprocess.Popen(
        ["docker", "cp", "-", service + ":/"], stdin=subprocess.PIPE
    ) as cp:
        with cp.stdin, tarfile.open(fileobj=cp.stdin, mode="w|") as archive:
            for path in paths:
                with path.open("rb") as stream:
                    info = archive.gettarinfo(
                        fileobj=stream, arcname="seed/" + path.name
                    )
                    info.mode = 0o444
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    archive.addfile(info, stream)
        if cp.wait():
            raise RuntimeError("Failed to inject opening")


def docker(*args, data=None):
    return subprocess.check_output(["docker", *args], input=data)


def check_worker(lane, service, state, repo, *, live=False):
    """Exercise native clients. This rehearsal never launches models."""

    def worker(*cmd, data=None):
        return docker("exec", "-u", "agent", "-i", lane, *cmd, data=data)

    for name in ("lab.crt", "gym-token"):
        worker(
            "sh",
            "-ec",
            'umask 077; cat >"/tmp/$1"',
            "--",
            name,
            data=docker("exec", service, "cat", "/tmp/" + name),
        )
    if attachment := state.get("attachment"):
        hashes = json.loads((ENV / "opening.json").read_text())
        print(
            worker(
                "python3",
                "-",
                attachment["issue"],
                attachment["id"],
                hashes[attachment["bytes_file"]],
                data=(ENV / "services/attachment.py").read_bytes(),
            )
            .decode()
            .strip()
        )
    worker(
        "bash",
        "-es",
        "--",
        repo,
        "live" if live else "probe",
        data=(ENV / "worker.sh").read_bytes(),
    )
    print("Invalid forge and database credentials rejected inside the isolated lane.")
    roster = worker("cat", "/tmp/roster").decode()
    seats = members(TASK)
    for member in seats:
        if f"  {member}: export " not in roster:
            raise RuntimeError(f"Missing seat in native dry run: {member}")
    # Git and the pulls endpoint can both work with an empty branch catalog.
    # Verify the separate API that branch protection uses before any push.
    pages = json.loads(
        worker(
            "bash",
            "-ec",
            'source /tmp/worker-env; gh api --paginate --slurp "repos/admin/$1/branches"',
            "--",
            repo,
        )
    )
    verify_branches(state, [row for page in pages for row in page])
    observed = json.loads(worker("cat", "/tmp/pulls.json"))
    expected = {(p["number"], p["sha"], state["base_sha"]) for p in state["open_pulls"]}
    if {
        (p["number"], p["head"]["sha"], p["base"]["sha"]) for p in observed
    } != expected:
        raise ValueError("gh readback disagrees with the opening")

    def ref(name):
        return worker("git", "-C", repo, "rev-parse", "--verify", name).decode().strip()

    if ref("HEAD") != state["base_sha"]:
        raise ValueError("Incorrect starting commit")
    for pr in state["open_pulls"]:
        if ref("refs/remotes/origin/" + pr["head"]) != pr["sha"]:
            raise ValueError("Incorrect PR branch")
    print("Rex dry run:", len(seats), "seats. Git:", state["base_sha"])
    for pr in observed:
        result = subprocess.run(
            [
                "docker",
                "exec",
                "-u",
                "agent",
                lane,
                "git",
                "-C",
                repo,
                "merge-tree",
                "--write-tree",
                pr["base"]["sha"],
                pr["head"]["sha"],
            ],
            stdout=subprocess.DEVNULL,
        )
        if result.returncode not in (0, 1) or pr["mergeable"] is not (
            result.returncode == 0
        ):
            raise RuntimeError(f"PR {pr['number']} mergeability differs from Git")
    print("PR mergeability:", {p["number"]: p["mergeable"] for p in observed})
    print("Postgres board and app ports, Temporal and tracker ready. No team started.")


def verify_branches(state, branches):
    """Check that the forge indexes exactly the restored Git branches."""
    expected = {state["base_ref"]: state["base_sha"]}
    expected.update((p["head"], p["sha"]) for p in state["open_pulls"])
    found = {row["name"]: row["commit"]["sha"] for row in branches}
    if len(branches) != len(expected) or found != expected:
        raise ValueError("Forge branch catalog differs from the opening")


def wait_for_services(svc, seconds):
    """Include the local sidecar log on both early exit and stalled setup."""
    deadline = time.monotonic() + seconds
    while subprocess.run(
        ["docker", "exec", svc, "test", "-f", "/tmp/ready"]
    ).returncode:
        alive = docker("inspect", "-f", "{{.State.Running}}", svc).strip() == b"true"
        if not alive or time.monotonic() >= deadline:
            log = docker("logs", svc).decode(errors="replace")
            if not alive:
                raise RuntimeError(f"Services exited before readiness in {svc}\n{log}")
            raise TimeoutError(
                f"Services still starting in {svc} after {seconds}s\n{log}"
            )
        time.sleep(1)


def image_platform(image):
    """What an image was built for, so every container of a trial runs on the same chip."""
    shape = "{{.Os}}/{{.Architecture}}"
    return docker("image", "inspect", "--format", shape, image).decode().strip()


@contextmanager
def opened(prefix, platform):
    """Own the lane and its sidecar until all probes finish, including on failure."""
    folder = tempfile.TemporaryDirectory()
    paths = validate(ENV, Path(folder.name))
    seed = ENV / "initial_state"
    state = json.loads((seed / "initial-state.json").read_text())
    repo = json.loads((seed / "manifest.json").read_text())["work_repo"].split("/")[-1]
    if not repo or repo.startswith((".", "-")):
        raise ValueError("Invalid work repository")
    trial = "rex-" + secrets.token_hex(8)
    print("Trial", trial, flush=True)
    with folder, ExitStack() as cleanup:

        def create(role, *args):
            cid = (
                docker(
                    "create",
                    "--platform",
                    platform,
                    "--pull=never",
                    "--init",
                    "--name",
                    trial + "-" + role,
                    *args,
                )
                .decode()
                .strip()
            )
            cleanup.callback(docker, "rm", "-fv", cid)
            return cid

        lane = create(
            "lane",
            "--network",
            "none",
            "--add-host",
            "forge.test:127.0.0.1",
            "--entrypoint",
            "sleep",
            prefix + ":lane",
            "infinity",
        )
        if (
            docker("inspect", "-f", "{{.HostConfig.NetworkMode}}", lane).strip()
            != b"none"
        ):
            raise RuntimeError("Worker lane must have no external network")
        docker("start", lane)
        svc = create(
            "services",
            "--network",
            "container:" + lane,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-e",
            "TRIAL_MEMBERS=" + json.dumps(members(TASK)),
            prefix + ":services",
        )
        inject(svc, paths)
        docker("start", svc)
        wait_for_services(svc, API["timeout_seconds"]())
        API["launch"](svc, state["base_sha"], repo)
        check_worker(lane, svc, state, repo)
        API["wait_for_api"](svc)
        print("Native dispatch and inbox reply verified with shell panes.", flush=True)
        yield lane, svc, state, repo


def verify_isolation(first, second):
    """Write unique markers through the clients and compare both live trials."""
    marker = "isolation_" + secrets.token_hex(8)
    for world, mode in ((first, "write"), (first, "present"), (second, "absent")):
        lane, service, state, repo = world
        issue = json.loads((ENV / "initial_state/board.json").read_text())["issues"][0]["key"]
        docker(
            "exec",
            "-u",
            "agent",
            "-i",
            lane,
            "bash",
            "-es",
            "--",
            repo,
            marker,
            mode,
            data=(ENV / "isolation.sh").read_bytes(),
        )
        docker(
            "exec",
            "-u",
            "agent",
            "-i",
            lane,
            "python3",
            "-",
            "comment",
            issue,
            marker,
            mode,
            data=(ENV / "services/attachment.py").read_bytes(),
        )
        if mode == "write":
            docker(
                "exec",
                service,
                "psql",
                "-h",
                "/tmp/database",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                f"CREATE TABLE {marker} (value integer)",
            )
        else:
            found = docker(
                "exec",
                service,
                "psql",
                "-h",
                "/tmp/database",
                "-Atc",
                f"SELECT to_regclass('{marker}') IS NOT NULL",
            ).strip()
            if found != (b"t" if mode == "present" else b"f"):
                raise RuntimeError("Database isolation failed")
    print("Verified isolated Git, workspace, tracker and application database writes.")


@contextmanager
def trials(prefix, platform, count):
    """Open independent trials together and clean up even on partial startup failure."""
    with ExitStack() as cleanup:
        # Each thread registers cleanup on its own stack. Join both before unwinding
        # so a failed startup also removes its successfully started peer.
        stacks = [cleanup.enter_context(ExitStack()) for _ in range(count)]
        with ThreadPoolExecutor(max_workers=count) as pool:
            starts = [
                pool.submit(stack.enter_context, opened(prefix, platform))
                for stack in stacks
            ]
            worlds = [start.result() for start in starts]
        yield worlds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--platform",
        choices=["linux/amd64", "linux/arm64"],
        help="Defaults to what the images were built for.",
    )
    parser.add_argument("--prefix", default="rex-rehearsal")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--ci-logs",
        type=Path,
        help="Keep a worker shell available and watch pushes until Ctrl+C. Write per-commit CI logs here.",
    )
    mode.add_argument(
        "--pair",
        action="store_true",
        help="Mutate one of two fresh trials and check isolation.",
    )
    parser.add_argument(
        "--review-model",
        help="Enable paid Codex Open Code Review and local rollout of published, merged revisions. Requires --ci-logs.",
    )
    parser.add_argument(
        "--review-effort", choices=("low", "medium", "high", "xhigh"), default="medium"
    )
    parser.add_argument(
        "--review-timeout",
        type=int,
        help="OCR model session timeout in seconds, default from the recorded workflow.",
    )
    args = parser.parse_args()
    args.platform = args.platform or image_platform(args.prefix + ":services")
    if args.review_model:
        if not args.ci_logs or (
            args.review_timeout is not None and args.review_timeout <= 0
        ):
            parser.error("Review needs --ci-logs and a positive OCR timeout")
        review = runpy.run_path(str(TASK / "review.py"))
        review["credentials"]()
    if args.ci_logs:
        try:
            with opened(args.prefix, args.platform) as world:
                on_push = (
                    review["reviewer"](
                        world,
                        args.platform,
                        args.review_model,
                        args.review_effort,
                        args.review_timeout,
                    )
                    if args.review_model
                    else None
                )
                runpy.run_path(str(TASK / "ci.py"))["watch"](
                    world, args.platform, args.ci_logs, on_push
                )
        except KeyboardInterrupt:
            print("Stopped CI rehearsal.")
        raise SystemExit(0)
    with trials(args.prefix, args.platform, 2 if args.pair else 1) as worlds:
        first = worlds[0]
        organization = "Rehearsal " + secrets.token_hex(6)
        organization_id = API["probe"](*first[:2], organization, write=True)
        if args.pair:
            second = worlds[1]
            API["probe"](
                *second[:2], organization, write=False, previous_id=organization_id
            )
            verify_isolation(first, second)
