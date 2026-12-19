"""Operator-controlled SE application build, migration and rollout in a running local lane."""

from pathlib import Path
import tempfile, tarfile, os, subprocess as sp, json, time, sys, re

root = Path(__file__).resolve().parent
lane = os.environ["GYM_LANE"]
forge = lane + "-forge"
sha = sys.argv[1]
assert re.fullmatch(r"th_task-[a-z0-9]+-env-[a-f0-9]+_lane", lane)
assert re.fullmatch("[a-f0-9]{40}", sha)
disk = "/tmp/ghdata/repos/admin/general-environments.git"
git = ["docker", "exec", forge, "git", "-C", disk]


def out(*cmd, data=None, timeout=30):
    return sp.check_output(cmd, input=data, text=True, timeout=timeout).strip()


def action(op, ref, name, log=""):
    return out(
        "docker",
        "exec",
        "-i",
        forge,
        "python",
        "-c",
        (root / "actions.py").read_text(),
        op,
        str(ref),
        sha,
        name,
        "workflow_run"
        if name == "Build images"
        else ("workflow_run" if name == "Deploy" else mode),
        data=log,
    )


def read():
    return json.loads(
        out("docker", "exec", lane, "curl", "-fsS", "http://127.0.0.1:8178/status")
    )


def current():
    assert out(*git, "rev-parse", "refs/heads/main") == sha


def wait_for(accepted, limit=250):
    for _ in range(limit):
        if (root / (lane + "-ocr") / "stop").exists():
            raise SystemExit("Lane closed")
        try:
            info = read()
        except sp.CalledProcessError:
            time.sleep(1)
            continue
        assert info["revision"] == sha
        if info["state"] in accepted:
            return info
        if info["state"] in ("failed", "reset_required"):
            raise RuntimeError(str(info))
        time.sleep(1)
    raise TimeoutError("release")


current()
image = "tts-gym:" + lane + "-" + sha
job = "Build images"
mode = os.environ.get("GYM_PHASE", "release")
run = None
try:
    if mode == "build":
        run = action("start", "main", job)
        paths = [
            "packages/ge-" + k
            for k in ("cli-core", "cloud-run-identity", "core", "criteria", "okf")
        ] + [
            "services/api",
            "services/worker",
            "services/orchestrator",
            "pyproject.toml",
            "uv.lock",
            "scripts/repo_scans.py",
            "okf/agents/catalog.json",
            "services/zero/publication.json",
        ]
        with (
            tempfile.TemporaryDirectory() as stage,
            sp.Popen(git + ["archive", sha, *paths], stdout=sp.PIPE) as src,
        ):
            with tarfile.open(mode="r|", fileobj=src.stdout) as arc:
                arc.extractall(stage, filter="data")
            for folder, dirs, files in os.walk(stage):
                for name in dirs + files:
                    path = Path(folder) / name
                    if not path.is_symlink():
                        path.chmod(
                            0o755
                            if path.is_dir() or path.stat().st_mode & 0o111
                            else 0o644
                        )
            assert src.wait() == 0
            sp.run(
                [
                    "docker",
                    "build",
                    "--network",
                    "none",
                    "-t",
                    image,
                    "--label",
                    "gym.owner=" + lane,
                    "--label",
                    "org.opencontainers.image.revision=" + sha,
                    "-f",
                    str(root / "Dockerfile"),
                    stage,
                ],
                check=True,
                timeout=480,
            )
        ident = out("docker", "image", "inspect", "-f", "{{.Id}}", image)
        current()
        action(
            "success",
            run,
            job,
            "Built " + ident + " from " + sha + " with network disabled",
        )
        run = None
        sys.exit(0)
    ident = out("docker", "image", "inspect", "-f", "{{.Id}}", image)
    assert ident == os.environ["GYM_BUILT"]
    current()
    for role in ("release", "control", "api"):
        c = lane + "-" + role
        if out("docker", "ps", "-aq", "--filter", "name=^/" + c + "$"):
            assert (
                out(
                    "docker", "inspect", "-f", '{{index .Config.Labels "gym.owner"}}', c
                )
                == lane
            )
            if role == "release":
                out("docker", "stop", "-t", "20", c)
                out(
                    "docker",
                    "cp",
                    c + ":/tmp/release.jsonl",
                    str(root / (lane + "-before-" + sha + ".jsonl")),
                )
            out("docker", "rm", "-f", c)
    sp.run(["bash", str(root / "backend.sh"), "arm", sha, "admin"], check=True)
    print(wait_for({"waiting", "migrating", "starting_app", "ready"}), flush=True)
    meta = wait_for({"migrating", "starting_app", "ready"}, limit=75)
    job = "Migrate database"
    run = action("start", meta["tag"], job)
    meta = wait_for({"starting_app", "ready"})
    verify = out(
        "docker",
        "exec",
        lane + "-pg",
        "psql",
        "-XAt",
        "-U",
        "postgres",
        "-d",
        "replay",
        "-c",
        "select version_num from alembic_version",
    )
    assert meta["pending"] == 0 and meta["head"] == verify
    action(
        "success",
        run,
        job,
        f"Release {meta['tag']} at {sha}, head {verify}, 0 pending. Verified in replay database.",
    )
    run = None
    job = "Deploy"
    run = action("start", meta["tag"], job)
    meta = wait_for({"ready"})
    current()
    health = [
        json.loads(
            out(
                "docker",
                "exec",
                lane,
                "curl",
                "-fsS",
                "http://127.0.0.1:8177/health/" + s,
            )
        )
        for s in ("ready", "temporal")
    ]
    assert all(x["status"] == "ok" for x in health) and meta["image"] == ident
    action(
        "success",
        run,
        job,
        sha
        + " healthy\n"
        + json.dumps(dict(sha=sha, image=ident, health=health, release=meta["tag"])),
    )
    run = None
    print("Verified", meta, health, flush=True)
except BaseException as exc:
    if run:
        action("failure", run, job, "Local " + job + " failed: " + type(exc).__name__)
    raise
