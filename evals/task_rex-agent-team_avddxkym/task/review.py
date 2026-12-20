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


def resolve_options(job, definitions, action, seconds=None):
    """Resolve the pinned action's inputs as data. Never evaluate workflow code or secrets."""
    steps = [step for step in job["steps"] if step.get("uses") == action]
    if len(steps) != 1:
        raise ValueError(f"Expected one review step pinned to {action}")
    supplied = steps[0].get("with", {})
    supported = {
        "llm_protocol",
        "llm_timeout",
        "review_task_timeout",
        "language",
        "stream_progress",
        "review_concurrency",
        "effort",
        "max_tokens_budget",
        "background",
        "ocr_version",
        "github_token",
        "llm_model",
    }
    unknown = supplied.keys() - (supported & definitions.keys())
    if unknown:
        raise ValueError("Unmapped OCR workflow inputs: " + ", ".join(sorted(unknown)))
    # Model routing belongs to the operator's card and credentials to the local
    # relay and forge. Never propagate a workflow expression into a subprocess.
    options = {}
    for key in sorted(supported - {"github_token", "llm_model"}):
        value = supplied.get(key, definitions.get(key, {}).get("default"))
        if value not in (None, ""):
            if not isinstance(value, str) or "${{" in value or "\x00" in value:
                raise ValueError("Unresolved OCR input: " + key)
            options[key] = value
    if (
        options.get("llm_protocol") != "agent-cli"
        or options.get("ocr_version", "source") != "source"
    ):
        raise ValueError("This reviewer needs the pinned source and agent-cli protocol")
    if seconds is not None:
        options["llm_timeout"] = str(seconds)
    for name in (
        "llm_timeout",
        "review_task_timeout",
        "review_concurrency",
        "max_tokens_budget",
    ):
        if name not in options and name in ("review_concurrency", "max_tokens_budget"):
            continue
        raw = options.get(name, "")
        if not re.fullmatch("[0-9]+", raw) or (
            int(raw) == 0 and name != "max_tokens_budget"
        ):
            raise ValueError("Expected positive whole units for OCR " + name)
        options[name] = str(int(raw))
    if int(options["review_task_timeout"]) > 120:
        raise ValueError("Pinned action accepts at most 120 minutes per review task")
    if options.get("stream_progress", "").lower() not in ("true", "false"):
        raise ValueError("Unresolved OCR stream_progress")
    options["stream_progress"] = options["stream_progress"].lower()
    if "timeout-minutes" in job:
        raw = job["timeout-minutes"]
        if not re.fullmatch("[0-9]+", raw) or int(raw) <= 0:
            raise ValueError("Unresolved review job timeout")
        options["job_timeout_minutes"] = raw
    return options


def inventory(job, metadata, action, options):
    """Compare every declared input by name and origin. Never serialize raw workflow values."""
    step = next(s for s in job["steps"] if s.get("uses") == action)
    supplied = step.get("with", {})
    sources = {
        "runtime model route": {"llm_model"},
        "isolated forge": {"github_token", "base_ref", "head_sha", "pr_number"},
        "operator relay": {
            "llm_url",
            "llm_auth_token",
            "llm_auth_header",
            "llm_extra_headers",
            "llm_extra_body",
            "llm_use_anthropic",
            "llm_reasoning_effort",
        },
        "local artifact storage": {"upload_artifacts"},
        "local poster": {"sticky_summary", "review_comment_batch_size", "node_version"},
        "inactive action feature": {
            "rule",
            "incremental",
            "incremental_overlap_threshold",
            "resolve_outdated",
            "route_severity_below",
            "route_categories",
            "checkpoint_range",
            "full_review",
        },
        "unset": {"background", "effort", "review_concurrency", "max_tokens_budget"},
    }
    inputs = {}
    for key, definition in metadata["inputs"].items():
        origin = (
            "workflow"
            if key in supplied
            else "default"
            if "default" in definition
            else "unset"
        )
        handling = next(
            (label for label, keys in sources.items() if key in keys), "unmapped"
        )
        if key in options:
            handling = "worker"
        inputs[key] = {"source": origin, "handling": handling}
    scopes = [job, *job["steps"], *metadata["runs"]["steps"]]
    bindings = {}
    for scope in scopes:
        for name, value in scope.get("env", {}).items():
            references = bindings.setdefault(name, set())
            for expression in re.findall(r"\$\{\{(.*?)\}\}", value):
                references.update(
                    re.findall(
                        r"\b(?:inputs|env|steps|github|secrets|vars)\.[a-zA-Z0-9_.-]+",
                        expression,
                    )
                )
    return {
        "action": action,
        "inputs": inputs,
        "environment_names": sorted(bindings),
        "bindings": {name: sorted(refs) for name, refs in sorted(bindings.items())},
        "effective": options,
    }


def automation(doc, stage):
    """Inventory source job interfaces, without running workflow steps or recording values."""
    jobs = doc["jobs"]
    if doc["name"] != stage["name"] or ("job" in stage and stage["job"] not in jobs):
        raise ValueError(
            "Workflow or job differs from the selected source: " + stage["path"]
        )
    summary = {}
    for name, job in jobs.items():
        steps = job.get("steps", [])
        summary[name] = {
            "parameters": sorted(
                {key for step in [job, *steps] for key in step.get("with", {})}
            ),
            "environment_names": sorted(
                {key for scope in [doc, job, *steps] for key in scope.get("env", {})}
            ),
            "outputs": sorted(job.get("outputs", {})),
            "secrets": sorted(job["secrets"])
            if isinstance(job.get("secrets"), dict)
            else [],
        }
    return {"path": stage["path"], "local_job": stage.get("job"), "jobs": summary}


def read_yaml(service, data):
    """Use the pinned service parser and preserve workflow strings such as on."""
    script = (
        "import json,sys,yaml; "
        "json.dump(yaml.load(sys.stdin.buffer, Loader=yaml.BaseLoader),sys.stdout)"
    )
    return json.loads(
        docker("exec", "-i", service, "python", "-I", "-c", script, data=data)
    )


def source_options(world, seconds=None, *, report=None):
    """Read the opening workflow and the action metadata verified at bootstrap."""
    import hashlib

    _, service, state, repo = world
    env = HERE.parent
    spec = json.loads((env / "sources.json").read_bytes())
    lock = json.loads((env / "services/api-lock.json").read_bytes())
    action = (
        spec["ocr"]["repository"].removeprefix("https://github.com/")
        + "@"
        + lock["ocr_revision"]
    )
    metadata = (env / "operator_inputs/ocr-action.yml").read_bytes()
    if hashlib.sha256(metadata).hexdigest() != lock["ocr_action"]:
        raise ValueError("Changed OCR action metadata")
    selector = spec["review"]
    revision = state["base_sha"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Invalid review source revision")

    def read_workflow(path):
        if not re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", path):
            raise ValueError("Expected a workflow under .github/workflows")
        data = docker(
            "exec",
            service,
            "git",
            "-C",
            f"/tmp/ghdata/repos/admin/{repo}.git",
            "show",
            revision + ":" + path,
        )
        return read_yaml(service, data)

    workflow = read_workflow(selector["workflow"])
    job = workflow["jobs"][selector["job"]]
    metadata = read_yaml(service, metadata)
    options = resolve_options(job, metadata["inputs"], action, seconds)
    if report is not None:
        summary = inventory(job, metadata, action, options)
        ci = json.loads((env / "ci.json").read_bytes())["workflow"]
        stages = json.loads((env / "services/release.json").read_bytes())["stages"]
        summary["automation"] = [
            automation(
                workflow,
                dict(
                    name=workflow["name"],
                    path=selector["workflow"],
                    job=selector["job"],
                ),
            ),
            *(
                automation(read_workflow(stage["path"]), stage)
                for stage in [ci, *stages]
            ),
        ]
        summary.update(
            workflow=selector["workflow"],
            job=selector["job"],
            revision=revision,
            approval_count=spec["forge"]["required_approving_review_count"],
        )
        if seconds is not None:
            summary["inputs"]["llm_timeout"]["source"] = "operator"
        report.write_text(json.dumps(summary, indent=2) + "\n")
    return options


def option_args(options):
    """Use identical, separate Docker arguments for preflight and live workers."""
    names = {
        "llm_timeout": "OCR_LLM_TIMEOUT",
        "review_task_timeout": "REVIEW_TASK_TIMEOUT",
        "stream_progress": "STREAM_PROGRESS",
        "language": "OCR_LANGUAGE",
        "review_concurrency": "OCR_REVIEW_CONCURRENCY",
        "effort": "OCR_REVIEW_EFFORT",
        "max_tokens_budget": "MAX_TOKENS_BUDGET",
        "background": "OCR_BACKGROUND",
    }
    return [
        arg
        for key, name in names.items()
        if key in options
        for arg in ("-e", f"{name}={options[key]}")
    ]


def check_options(service, options):
    """Parse the worker's flags with the pinned OCR binary before any model call."""
    docker(
        "exec",
        "-i",
        *option_args(options),
        service,
        "bash",
        "-s",
        "--",
        "--check-options",
        data=(HERE / "run.sh").read_bytes(),
    )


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


def run(world, platform, base, head, model, effort, options, output):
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
        for name in (
            "agent_cli.py",
            "agent-cli.toml",
            "report-unreviewed.sh",
            "ocr",
            "session.py",
        ):
            if name == "ocr":
                data = docker("exec", service, "cat", "/usr/local/bin/ocr")
            elif name == "session.py":
                data = (HERE / name).read_bytes()
            else:
                data = docker(*git, "show", source + name)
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
        config = dict(
            url=url,
            key=key,
            model=model,
            bind=bind,
            timeout_seconds=int(options["llm_timeout"]),
        )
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
            *option_args(options),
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
                cmd,
                stdin=pack,
                stderr=log,
                stdout=subprocess.PIPE,
                timeout=int(options["job_timeout_minutes"]) * 60
                if "job_timeout_minutes" in options
                else None,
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


def setup_forge(world, policy=None):
    """Restore the captured approval requirement independently of bot comments and Rex stops."""
    _, service, state, repo = world
    if policy is None:
        policy = json.loads((HERE.parent / "sources.json").read_bytes()).get(
            "forge", {}
        )
    count = policy.get("required_approving_review_count")
    if type(count) is not int or count < 0:
        raise ValueError("Missing or invalid captured forge approval policy")
    forge(service, repo, "setup", state["base_ref"], str(count))


def reviewer(world, platform, model, effort, timeout=None, *, report=None):
    """Attach one reviewer to a fresh world. Only an explicit opt-in spends credits."""
    credentials()
    _, service, state, repo = world
    options = source_options(world, timeout, report=report)
    check_options(service, options)
    setup_forge(world)

    def process(pr, head, output):
        """Keep CI, reviewer completion, and independent approval as separate records."""
        report = {
            "pr": pr,
            "received": time.time(),
            "head": head,
            "model": model,
            "effort": effort,
            "options": options,
            "state": "error",
        }
        try:
            docker("exec", service, "python", "/lab/refresh.py")
            job, base = forge(service, repo, "begin", pr, head).split()
            report.update(job=job, base=base, started=time.time())
            try:
                result = run(
                    world, platform, base, head, model, effort, options, output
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
