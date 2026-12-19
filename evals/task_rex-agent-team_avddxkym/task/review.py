"""Run the pinned Open Code Review action in a fresh, isolated copy of the lane."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent / "environment/review"


def docker(*args, data=b""):
    return subprocess.check_output(["docker", *args], input=data)


def credentials():
    """Only the trusted relay receives this operator-supplied HTTPS credential."""
    for source in ("LANE_PROXY", "TEAM_MODEL_UPSTREAM"):
        url = os.environ.get(source, "").rstrip("/").removesuffix("/v1")
        key = os.environ.get(source + "_KEY", "")
        if url and key:
            break
    else:
        raise ValueError("Review needs a matching proxy URL and key")
    parsed = urlsplit(url)
    if (
        not key
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Set LANE_PROXY to the HTTPS proxy root and LANE_PROXY_KEY to its key"
        )
    return url, key


def valid(result, base, head, paths, statuses):
    """Reject partial coverage, a different revision and failed model calls."""
    manifest = result["manifest"]
    coverage = manifest["coverage"]
    selected = {x["path"] for x in coverage["selected"]}
    completed = {x["path"] for x in coverage["completed"]}
    if (
        set(statuses) != {"200"}
        or result["status"] != "complete"
        or manifest["input"]["resolved_base"] != base
        or manifest["input"]["resolved_head"] != head
        or coverage.get("failed")
        or not selected
        or selected != completed
        or not selected <= paths
    ):
        raise ValueError("Incomplete review or wrong revision")


def run(world, platform, base, head, model, effort, timeout, output):
    """Review just the two Git trees and intervening commits. No live lane mounts."""
    lane, service, state, repo = world
    url, key = credentials()
    git = ("exec", "-i", service, "git", "-C", f"/tmp/ghdata/repos/admin/{repo}.git")
    if not all(
        re.fullmatch("[0-9a-f]{40}", sha) for sha in (base, head, state["base_sha"])
    ):
        raise ValueError("Invalid review revisions")
    paths = set(
        docker(*git, "diff", "--name-only", "-z", base, head)
        .decode()
        .strip("\0")
        .split("\0")
    )
    if paths == {""} or docker(*git, "merge-base", base, head).decode().strip() != base:
        raise ValueError("Expected a nonempty diff rebased onto the current base")
    objects = docker(*git, "rev-list", "--objects", base + ".." + head)
    objects += base.encode() + b"\n" + docker(*git, "rev-parse", base + "^{tree}")
    objects += docker(*git, "ls-tree", "-r", "-t", "--format=%(objectname)", base)
    net = "ocr-" + secrets.token_hex(8)
    with ExitStack() as stack:
        # Isolated mode leaves the internal bridge without a host gateway.
        docker(
            "network",
            "create",
            "--internal",
            "--opt",
            "com.docker.network.bridge.gateway_mode_ipv4=isolated",
            "--ipv6=false",
            net,
        )
        stack.callback(docker, "network", "rm", net)

        def start(existing, network):
            image = docker("inspect", "-f", "{{.Image}}", existing).decode().strip()
            cid = (
                docker(
                    "run",
                    "--init",
                    "-d",
                    "--pull=never",
                    "--platform",
                    platform,
                    # Same disposable worker budget as the isolated CI runner.
                    "--memory=4g",
                    "--cpus=3",
                    "--pids-limit=512",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges",
                    "--network",
                    network,
                    "--entrypoint",
                    "sleep",
                    image,
                    "infinity",
                )
                .decode()
                .strip()
            )
            stack.callback(
                subprocess.run, ["docker", "rm", "-fv", cid], capture_output=True
            )
            return cid

        relay = start(service, "bridge")
        docker("network", "connect", net, relay)
        bind = json.loads(docker("inspect", relay))[0]["NetworkSettings"]["Networks"][
            net
        ]["IPAddress"]
        worker = start(lane, net)
        docker("exec", worker, "mkdir", "/tmp/tools")
        # Copy the binary and command templates from trusted sources only.
        source = state["base_sha"] + ":packages/plugins/open-code-review/"
        for name in ("agent_cli.py", "agent-cli.toml", "report-unreviewed.sh", "ocr"):
            data = (
                docker("exec", service, "cat", "/usr/local/bin/ocr")
                if name == "ocr"
                else docker(*git, "show", source + name)
            )
            docker(
                "exec",
                "-i",
                worker,
                "sh",
                "-ec",
                'cat >"/tmp/tools/$1"; chmod 700 "/tmp/tools/$1"',
                "--",
                name,
                data=data,
            )
        docker(
            "exec",
            "-i",
            worker,
            "sh",
            "-ec",
            "cat >/tmp/run.sh",
            data=(HERE / "run.sh").read_bytes(),
        )
        config = dict(url=url, key=key, model=model, bind=bind, timeout_seconds=timeout)
        # Drain the relay during inference. A long review must never block on
        # a full pipe while the CLI waits for the next response.
        statuses = []
        proc = subprocess.Popen(
            [
                "docker",
                "exec",
                "-i",
                relay,
                "python",
                "-c",
                (HERE / "relay.py").read_text(),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        stack.callback(proc.stdout.close)
        stack.callback(proc.wait)
        reader = None

        def stop_relay():
            proc.kill()
            if reader is not None:
                reader.join()

        stack.callback(stop_relay)
        with proc.stdin:
            proc.stdin.write((json.dumps(config) + "\n").encode())
        if proc.stdout.readline().strip() != b"ready":
            raise RuntimeError("Review relay did not start")
        reader = threading.Thread(
            target=lambda: statuses.extend(
                line.decode().strip() for line in proc.stdout
            )
        )
        reader.start()
        cmd = [
            "docker",
            "exec",
            "-i",
            "-e",
            "RELAY=" + bind,
            "-e",
            "EFFORT=" + effort,
            "-e",
            "OCR_LLM_MODEL=" + model,
            "-e",
            "OCR_LLM_TIMEOUT=" + str(timeout),
            worker,
            "bash",
            "/tmp/run.sh",
            base,
            head,
        ]
        with (
            tempfile.TemporaryFile() as pack,
            (output / "review.log").open("wb") as log,
        ):
            subprocess.run(
                ["docker", *git, "pack-objects", "--stdout"],
                input=objects,
                stdout=pack,
                check=True,
            )
            pack.seek(0)
            completed = subprocess.run(
                cmd, stdin=pack, stderr=log, stdout=subprocess.PIPE
            )
        docker("rm", "-fv", relay)
        reader.join()
        (output / "responses.json").write_text(json.dumps(statuses))
        completed.check_returncode()
        result = json.loads(completed.stdout)
        (output / "review.json").write_bytes(completed.stdout)
        valid(result, base, head, paths, statuses)
        return result


def forge(service, repo, action, *args):
    """Run the trusted app controller only inside this trial's services container."""
    return (
        docker(
            "exec",
            "-i",
            service,
            "python",
            "-",
            action,
            repo,
            *args,
            data=(HERE / "forge.py").read_bytes(),
        )
        .decode()
        .strip()
    )


def publish(service, repo, pr, job, result):
    """Post the completed result with a short-lived, local installation token."""
    docker("exec", service, "python", "/lab/refresh.py")
    forge(service, repo, "issue")
    try:
        return json.loads(
            docker(
                "exec",
                "-i",
                "-e",
                "NODE_EXTRA_CA_CERTS=/tmp/lab.crt",
                service,
                "node",
                "/lab/post.mjs",
                repo,
                pr,
                job,
                data=json.dumps(result).encode(),
            )
        )
    finally:
        docker("exec", service, "rm", "-f", "/tmp/bot-token")


def reviewer(world, platform, model, effort, timeout):
    """Attach one reviewer to a fresh world. Only an explicit opt-in spends credits."""
    credentials()
    _, service, state, repo = world
    forge(service, repo, "setup", state["base_ref"])

    def process(pr, head, output):
        """Keep CI, reviewer completion, and independent approval as separate records."""
        report = {
            "pr": pr,
            "received": time.time(),
            "head": head,
            "model": model,
            "effort": effort,
            "state": "error",
        }
        try:
            docker("exec", service, "python", "/lab/refresh.py")
            job, base = forge(service, repo, "begin", pr, head).split()
            report.update(job=job, base=base, started=time.time())
            try:
                result = run(
                    world, platform, base, head, model, effort, timeout, output
                )
                report["finished"] = time.time()
                record = publish(service, repo, pr, job, result)
                if record["head"] != head:
                    raise ValueError("Unexpected review revision")
                report["publication"] = record
                report["posted"] = time.time()
                docker("exec", service, "python", "/lab/refresh.py")
                forge(service, repo, "current", pr, head, base)
            except BaseException:
                forge(service, repo, "finish", job, head, "failure")
                raise
            forge(service, repo, "finish", job, head, "success")
            report["state"] = "success"
        except Exception as error:
            report["error"] = type(error).__name__
            print(f"Review error for {head}: {type(error).__name__}", flush=True)
        finally:
            (output / "review-report.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )
        return report["state"]

    return process
