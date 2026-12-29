"""Trusted operator services for this isolated installation only."""

import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def replace_models(pairs, seats, members, native, review):
    """Apply exact, simultaneous swaps across Harbor, Rex and Open Code Review."""
    rows = [*seats, *members, *native, review]
    originals = [
        row.get("model", "").replace("{reasoning}", row.get("reasoning") or "")
        for row in rows
    ]
    missing = pairs.keys() - set(originals)
    if missing:
        raise ValueError(
            "No matching team or review model for " + ", ".join(sorted(missing))
        )
    for row, old in zip(rows, originals, strict=True):
        if old in pairs:
            row["model"] = pairs[old]


def trial_models(environment, review, dest):
    """Update only this trial's disposable lineup before any model can run."""
    raw = os.environ.get("TEAM_MODEL_REPLACEMENTS")
    raw = raw or "{}"

    lane = environment.lane.id
    path = "/tmp/trial-roster.json"
    profile = json.loads(
        subprocess.check_output(["docker", "exec", "-u", "agent", lane, "cat", path])
    )
    seats = environment.team_seats
    replace_models(
        json.loads(raw),
        seats,
        environment.team_group["members"],
        [profile["orchestrator"], *profile["seats"]],
        review,
    )
    subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            "-u",
            "agent",
            lane,
            "sh",
            "-ec",
            'cat > "$1"',
            "sh",
            path,
        ],
        input=json.dumps(profile).encode(),
        check=True,
    )
    models = {row["name"]: row["model"] for row in seats}
    (dest / "model-routes.json").write_text(
        json.dumps({"seats": models, "review": review["model"]}, indent=2) + "\n"
    )
    return {"GYM_REVIEW_MODEL": review["model"]}


def preserve(environment, logs):
    lane = environment.lane.id
    for container, path, name in [
        (lane + "-forge", "/tmp/forge-updates.jsonl", "updates.jsonl"),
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
        find .claude/projects .codex/sessions .gemini/antigravity-cli .pi/agent/sessions .cursor/projects .lane-commits runs/probe -type f \\( -name '*.jsonl' -o -name 'start.json' -o -name 'end.json' -o -name 'team.toml' -o -name 'board*.json' -o -path 'runs/probe/inbox/*/*.json' \\) -print0 2>/dev/null | tar -cf - --null -T -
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
                "ci/**/releases/*/snapshot/manifest.json",
                "ci/**/releases/*/snapshot/landed.bundle",
                "ci/**/releases/*/snapshot/replay.dump",
                "operator-projection.json",
                "release.jsonl",
                "updates.jsonl",
                "independent-change.json",
                "deployment.json",
            ),
        ),
        (
            native,
            "native",
            (
                "state/initial/*",
                "state/final/*",
                "*-observations.jsonl",
                "forge-observer.error",
                "grader-image.txt",
                "grader-image-id.txt",
                "commits.jsonl",
                "commits/*.bundle",
                "probes/*/*.json",
                "probes/*/*.error",
                "ci/**/report.json",
                "ci/**/releases/*/snapshot/manifest.json",
                "ci/**/releases/*/snapshot/landed.bundle",
                "ci/**/releases/*/snapshot/replay.dump",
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
