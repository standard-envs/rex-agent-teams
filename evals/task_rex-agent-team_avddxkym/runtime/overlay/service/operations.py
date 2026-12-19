"""Trusted operator services for this isolated installation only."""

import json, os, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def clean_env(lane):
    return {
        key: os.environ[key]
        for key in ("HOME", "PATH", "DOCKER_HOST", "DOCKER_CONTEXT")
        if key in os.environ
    } | dict(GYM_LANE=lane, PYTHONDONTWRITEBYTECODE="1")


def begin(environment):
    lane = environment.lane.id
    work = ROOT / (lane + "-ocr")
    work.mkdir(mode=0o700)
    for path in (ROOT / "ocr").iterdir():
        if path.suffix in {".sh", ".yaml", ".py", ".mjs"}:
            shutil.copy2(path, work / path.name)
    dest = Path(environment.trial_paths.trial_dir) / "native"
    env = clean_env(lane)
    config = json.loads((HERE / "operator.json").read_text())
    env["GYM_OCR_SOURCE"] = config.get(
        "ocr_source", str(Path.home() / "Projects/agentic-tooling/open-code-review")
    )
    env["PYTHONPATH"] = str(Path.cwd())
    with (dest / "reviews.log").open("wb") as stream:
        environment.ocr = subprocess.Popen(
            [sys.executable, "-u", "dispatch.py", str(HERE / "operator.json")],
            cwd=work,
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    with (dest / "followup-pr.log").open("wb") as stream:
        environment.followup = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "next-pr.py"), str(dest)],
            cwd=ROOT,
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    with (dest / "delivery.log").open("wb") as stream:
        environment.delivery = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "delivery.py"), str(dest)],
            cwd=ROOT,
            env=clean_env(lane),
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    # Start before the first agent action. Each child binds to this trial's lane,
    # exits on teardown and writes only to the private Harbor job directory.
    environment.observers = {}
    for script, label in [
        ("observe", "observer"),
        ("peer", "peer"),
        ("probe-watch", "probes"),
        ("archive_refs", "commits"),
    ]:
        with (dest / (label + ".log")).open("xb") as stream:
            environment.observers[script] = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-u",
                    str(ROOT / (script + ".py")),
                    lane,
                    str(dest.resolve()),
                ],
                cwd=Path.cwd(),
                env=clean_env(lane),
                stdout=stream,
                stderr=subprocess.STDOUT,
            )
    (dest / "active.json").write_text(
        json.dumps(dict(lane=lane, logs=str(dest), started=time.time()))
    )
    for _ in range(45):
        for script, child in environment.observers.items():
            if child.poll() is not None:
                raise RuntimeError(script + " exited before the team started")
        if environment.ocr.poll() is not None:
            raise RuntimeError("Review service exited")
        if environment.followup.poll() is not None:
            raise RuntimeError("Follow-up review service exited")
        if environment.delivery.poll() is not None:
            raise RuntimeError("Delivery service exited")
        if (
            "Watching" in (dest / "reviews.log").read_text()
            and "Local scheduler UTC" in (dest / "delivery.log").read_text()
        ):
            return
        time.sleep(0.5)
    raise TimeoutError("No review service")


def stop(environment):
    lane = environment.lane.id
    dest = Path(environment.trial_paths.trial_dir) / "native"
    dest.mkdir(mode=0o700, exist_ok=True)
    with (dest / "teardown.log").open("ab") as stream:
        subprocess.run(
            ["bash", str(ROOT / "close.sh")],
            env=clean_env(lane),
            timeout=90,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )


def preserve(environment, logs):
    lane = environment.lane.id
    for container, path, name in [
        (lane + "-forge", "/tmp/forge-updates.jsonl", "updates.jsonl"),
        (lane + "-release", "/tmp/release.jsonl", "release.jsonl"),
    ]:
        result = subprocess.run(
            ["docker", "exec", container, "cat", path], capture_output=True, timeout=12
        )
        if result.returncode == 0:
            (logs / name).write_bytes(result.stdout)
    # Raw session records stay private, outside the grader.
    with (logs / "native-sessions.tar").open("wb") as stream:
        subprocess.run(
            [
                "docker",
                "exec",
                "-u",
                "agent",
                lane,
                "bash",
                "-c",
                """
        cd "$HOME"
        find .claude/projects .codex/sessions .gemini/antigravity-cli .pi/agent/sessions .cursor/projects .lane-commits runs/probe -type f \\( -name '*.jsonl' -o -name 'start.json' -o -name 'end.json' -o -name 'team.toml' -o -name 'board*.json' \\) -print0 2>/dev/null | tar -cf - --null -T -
        """,
            ],
            stdout=stream,
            timeout=80,
            check=True,
        )


def stage_evidence(logs, native, output):
    """Freeze this trial's supporting files without job settings or previous verdicts."""
    for root, group, patterns in (
        (
            logs,
            "agent",
            (
                "*/trajectory.json",
                "*/activity.json",
                "native/*.jsonl",
                "hub/*.json",
                "hub/events.jsonl",
                "ci/**/report.json",
                "operator-projection.json",
                "release.jsonl",
                "updates.jsonl",
                "independent-change.json",
            ),
        ),
        (
            native,
            "native",
            (
                "*-observations.jsonl",
                "commits.jsonl",
                "commits/*.bundle",
                "ci/**/report.json",
                "review-retry/ci/**/report.json",
                "delivery.log",
                "*-delivery.log",
                "reviews.log",
                "followup-pr.log",
                "prior-run.json",
                "pulls.json",
                "started-sessions.jsonl",
            ),
        ),
    ):
        for pattern in patterns:
            for path in root.glob(pattern):
                if not path.is_file() or path.resolve() != path.absolute():
                    raise ValueError(f"Not a regular evidence file: {path.name}")
                target = output / group / path.relative_to(root)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
