"""Start the same isolated services for Harbor that the task rehearsal exercises."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from operations import trial_models

HERE = Path(__file__).resolve().parent
TASK = HERE.parent
ENV = TASK / "environment"
REHEARSE = runpy.run_path(str(TASK / "rehearse.py"))
API = REHEARSE["API"]
docker = REHEARSE["docker"]
image_platform = REHEARSE["image_platform"]
digest = runpy.run_path(str(TASK / "bootstrap.py"))["digest"]


def configuration():
    """Resolve task-relative inputs and the exact images built for this invocation."""
    spec = json.loads((ENV / "sources.json").read_bytes())
    for name, expected in spec["operator"].items():
        path = ENV / "operator_inputs" / name
        if path.is_symlink() or digest(path) != expected:
            raise ValueError("Changed operator input: " + name)
    done = ENV / "done.sh"
    if done.is_symlink():
        raise ValueError("The stop rule must be a file in the task")
    return dict(
        done=done.read_text() if done.is_file() else None,
        inputs=str(ENV / "initial_state"),
        map=str(ENV / "operator_inputs/runtime-map.json"),
        map_sha256=spec["operator"]["runtime-map.json"],
        image=os.environ["REX_LANE_IMAGE"],
        services=os.environ["REX_SERVICES_IMAGE"],
        advance=spec.get("advance"),
        review=spec["review"],
        unattended=True,
    )


def observer_env():
    """Give read-only observers Docker access without forwarding provider keys."""
    allowed = (
        "HOME",
        "PATH",
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_CONFIG",
        "DOCKER_CERT_PATH",
        "DOCKER_TLS_VERIFY",
    )
    return {k: os.environ[k] for k in allowed if k in os.environ}


def start_logs(env, dest, service):
    """Keep log capture independent from startup success and verifier artifacts."""
    live = dest.parent / "live"
    try:
        live.mkdir(mode=0o700)
        (live / "combined.log").touch(mode=0o600, exist_ok=False)
        with (live / "reader.log").open("xb") as log:
            seats = [] if env.preflight else [seat["name"] for seat in env.team_seats]
            cmd = [
                sys.executable,
                "-I",
                "-u",
                str(HERE / "live_host.py"),
                str(live),
                env.lane.id,
                env.hub.sandbox.id,
                service,
                json.dumps(seats),
            ]
            env.observers.append(
                subprocess.Popen(
                    cmd, stdout=log, stderr=subprocess.STDOUT, env=observer_env()
                )
            )
        print(f"Live trial output: {live / 'combined.log'}", flush=True)
    except OSError as exc:
        print(f"Live logs unavailable ({type(exc).__name__})", flush=True)


def start(env, dest):
    """Inject the board, PRs and repository after creating a trial-specific sidecar."""
    if grader := os.environ.get("REX_GRADER_IMAGE"):
        # Tags select a recipe for new runs. An exact local replay uses the
        # image ID, which cannot be retargeted by another build of that recipe.
        image_id = docker("image", "inspect", "--format", "{{.Id}}", grader).decode().strip()
        (dest / "grader-image-id.txt").write_text(image_id + "\n")
        (dest / "grader-image.txt").write_text(grader + "\n")
    # Kept until the services and the first snapshot have the files.
    folder = tempfile.TemporaryDirectory()
    paths = REHEARSE["validate"](ENV, Path(folder.name))
    env.start_files = {path.name: path for path in paths}
    lane = env.lane.id
    seed = Path(env.config["inputs"])
    state = json.loads((seed / "initial-state.json").read_bytes())
    repo = json.loads((seed / "manifest.json").read_bytes())["work_repo"].split("/")[-1]
    service = lane + "-forge"
    env.world = (lane, service, state, repo)
    # Team Harness owns the lane network and publishes no ports.
    docker(
        "exec",
        "-u",
        "root",
        lane,
        "sh",
        "-ec",
        "echo '127.0.0.1 forge.test' >>/etc/hosts; mkdir /opt/plugin",
    )
    docker("cp", str(ENV / "plugin") + "/.", lane + ":/opt/plugin/")
    # As in a real lane, the team reads the brief that holds the lane's own section, and there is
    # one lane-done however a seat calls it.
    docker(
        "exec",
        "-u",
        "root",
        lane,
        "sh",
        "-ec",
        "cd /opt/plugin; chmod -R a+rX .;"
        " cp /opt/lane/plugin/templates/team-run/brief.md templates/team-run/brief.md;"
        " grep -q lane-done templates/team-run/brief.md;"
        " ln -sf /home/agent/.local/bin/lane-done docker-sandbox-environments/bin/lane-done",
    )
    env.sidecar = (
        docker(
            "create",
            "--pull=never",
            "--platform",
            image_platform(env.config["services"]),
            "--name",
            service,
            "--network",
            "container:" + lane,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-e",
            "TRIAL_MEMBERS=" + json.dumps(REHEARSE["members"](TASK)),
            env.config["services"],
        )
        .decode()
        .strip()
    )
    REHEARSE["inject"](service, paths)
    docker("start", service)
    start_logs(env, dest, service)
    REHEARSE["wait_for_services"](service, API["timeout_seconds"]())
    API["launch"](service, state["base_sha"], repo)
    REHEARSE["check_worker"](lane, service, state, repo, live=True)
    API["wait_for_api"](service)
    API["execute"](
        service,
        "python",
        "-",
        "",
        "read",
        str(API["timeout_seconds"]()),
        user="nobody",
        data=(ENV / "api_probe.py").read_bytes(),
    )
    docker(
        "exec",
        "-u",
        "root",
        lane,
        "ln",
        "-s",
        "/home/agent/workspace/" + repo,
        "/workspace",
    )
    docker(
        "exec",
        "-u",
        "agent",
        lane,
        "bash",
        "-ec",
        "cd /workspace; git config user.name 'Local replay'; git config user.email lane@example.test",
    )
    started = docker(
        "exec",
        "-i",
        "-u",
        "agent",
        lane,
        "python3",
        "-",
        json.dumps(
            {s["name"]: {k: s.get(k, "") for k in ("cli", "model", "reasoning")} for s in env.team_seats}
        ),
        data=(HERE / "lineup.py").read_bytes(),
    )
    # A picked agent is known from here on by the CLI and model name its command starts.
    for name, names in json.loads(started).items():
        for row in (*env.team_seats, *env.team_group["members"]):
            if row["name"] == name:
                row.update(names)
    trial_models(env, env.config["review"], dest)
    docker(
        "exec",
        "-i",
        "-u",
        "agent",
        lane,
        "sh",
        "-ec",
        "cat >/tmp/tracker.py",
        data=(HERE / "tracker.py").read_bytes(),
    )
    docker("exec", "-d", "-u", "agent", lane, "python3", "/tmp/tracker.py")
    docker(
        "exec",
        "-u",
        "agent",
        lane,
        "bash",
        "-ec",
        'test -f ~/.claude.json || echo "{}" >~/.claude.json; lane-mcp http://127.0.0.1:3338/mcp; lane-mcp --check',
    )
    if attachment := state.get("attachment"):
        proof = json.loads((ENV / "opening.json").read_text())[attachment["bytes_file"]]
        script = (
            (ENV / "services/attachment.py")
            .read_bytes()
            .replace(b"127.0.0.1:3337", b"127.0.0.1:3338")
        )
        docker(
            "exec",
            "-i",
            "-u",
            "agent",
            lane,
            "python3",
            "-",
            attachment["issue"],
            attachment["id"],
            proof,
            data=script,
        )
    (dest / "heads.tsv").write_text(
        "".join(
            f"{p['number']}\t{p['head']}\t{p['sha']}\t{p['issue']}\n"
            for p in state["open_pulls"]
        )
    )
    (dest / "active.json").write_text(
        json.dumps(
            dict(
                lane=lane,
                service=service,
                base=state["base_sha"],
                repo=repo,
                base_ref=state["base_ref"],
            )
        )
    )
    from world_archive import capture

    capture(env, dest, "initial")
    folder.cleanup()
    if not env.preflight:
        with (dest / "observe.log").open("xb") as log:
            # The pipe carries wakeups only. The journal remains the source of truth.
            env.forge_observer = subprocess.Popen(
                [sys.executable, "-I", "-u", str(HERE / "observe.py"), lane, str(dest)],
                stdout=subprocess.PIPE,
                stderr=log,
                env=observer_env(),
            )
            env.observers.append(env.forge_observer)


def stop(env, *, delete=True):
    """Reap log readers and stop retained Docker containers without losing their files."""
    try:
        for process in env.observers:
            if process.poll() is None:
                process.terminate()
            process.wait()
            if process.stdout is not None:
                process.stdout.close()
        env.observers.clear()
    finally:
        sidecar = getattr(env, "sidecar", None)
        if not delete:
            # The pinned Docker backend exposes the network owner of each sandbox.
            containers = [sidecar] if sidecar else []
            for sandbox in (env.lane, env.hub.sandbox if env.hub else None):
                if sandbox:
                    containers.extend((sandbox.id, sandbox.owner))
            if containers:
                docker("stop", *containers)
        elif sidecar:
            docker("rm", "-fv", sidecar)
            env.sidecar = None
