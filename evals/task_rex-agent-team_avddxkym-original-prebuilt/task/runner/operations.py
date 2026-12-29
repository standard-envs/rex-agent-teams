"""Trusted operator services for this isolated installation only."""

import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


CLI_DEFAULTS = {
    "pi": {
        "reasoning": "max",
        "command": "pi --model deepseek/{model} --thinking {reasoning}",
    },
    "claude": {
        "reasoning": "",
        "command": "claude --dangerously-skip-permissions --disallowedTools Agent,Workflow --model {model}",
    },
    "codex": {
        "reasoning": "high",
        "command": "codex --dangerously-bypass-approvals-and-sandbox -c agents.enabled=false --model {model} -c 'model_reasoning_effort=\"{reasoning}\"'",
    },
    "cursor-agent": {
        "reasoning": "high",
        "command": "cursor-agent --yolo --trust --approve-mcps --no-subagents --disallowed-tools Execute --model {model}",
    },
    "agy": {
        "reasoning": "high",
        "command": "agy --dangerously-skip-permissions --model {model}",
    },
}


OPENING_CLIS = ("claude", "pi")
CLI_SELECTOR_ALIASES = {"claude-code": "claude"}


def _norm_cli(name):
    raw = str(name or "").strip()
    return CLI_SELECTOR_ALIASES.get(raw, raw)


def _check_model_name(name, label):
    if (
        not isinstance(name, str)
        or not name
        or name.startswith("-")
        or any(ch.isspace() for ch in name)
    ):
        raise ValueError(f"Invalid {label}: {name!r}")
    return name


def _parse_target(value, label):
    """Parse either a bare model ID or a `<cli>:<model>` pair that swaps both CLI and model."""
    _check_model_name(value, label)
    head, sep, rest = value.partition(":")
    head = _norm_cli(head)
    if sep and head in CLI_DEFAULTS:
        _check_model_name(rest, label)
        if head == "pi":
            rest = rest.removeprefix("deepseek/")
            _check_model_name(rest, label)
            if "/" in rest:
                raise ValueError(
                    f"Invalid {label}: {value!r} (Pi targets must be a bare model ID or 'deepseek/<model>')"
                )
        return head, rest
    return None, value


def _row_names(group, *, positional=False):
    names = []
    for idx, row in enumerate(group):
        name = str(row.get("name") or "").strip()
        if not name and positional:
            name = "orchestrator" if idx == 0 else f"agent{idx}"
        names.append(name)
    return names


def replace_models(
    pairs, seats, members, native, review, *, override=None, opening_seats=None
):
    """Apply per-seat (`seat:<name>`), exact-model, per-CLI (`cli:<cli>`), and wildcard swaps across Harbor and Rex seats.

    Replacement values may be a bare model ID (preserving the seat's CLI) or `<cli>:<model>`
    (for example `pi:deepseek-flash`) to switch both the seat's CLI/command and model at runtime.
    Open Code Review (`review`) is part of the static CI pipeline and stays untouched by
    all runtime overrides and replacements.
    """
    if pairs is None:
        pairs = {}
    if not isinstance(pairs, dict):
        raise ValueError("TEAM_MODEL_REPLACEMENTS must be a JSON object")
    rows = [*seats, *members, *native, review]
    row_kinds = (
        ["seat"] * len(seats)
        + ["member"] * len(members)
        + ["native"] * len(native)
        + ["review"]
    )
    row_names = [
        *_row_names(seats),
        *_row_names(members),
        *_row_names(native, positional=True),
        "",
    ]
    originals = [
        row.get("model", "").replace("{reasoning}", row.get("reasoning") or "")
        for row in rows
    ]
    row_clis = [
        _norm_cli(row.get("cli") or row.get("harness") or "")
        for row in rows
    ]
    by_seat = {}
    exact = {}
    by_cli = {}
    wildcard = None
    for k, v in pairs.items():
        if k == "*":
            wildcard = _parse_target(v, "wildcard model replacement")
        elif isinstance(k, str) and k.startswith("seat:") and len(k) > 5:
            by_seat[k[5:].strip()] = _parse_target(v, f"replacement for {k}")
        elif isinstance(k, str) and k.startswith("cli:") and len(k) > 4:
            by_cli[_norm_cli(k[4:])] = _parse_target(v, f"replacement for {k}")
        else:
            exact[k] = _parse_target(v, f"replacement for {k}")
    parsed_override = (
        _parse_target(override, "TEAM_MODEL_OVERRIDE") if override is not None else None
    )
    fallback = parsed_override or wildcard

    known_seats = {n for n in row_names if n}
    missing_seats = by_seat.keys() - known_seats
    if missing_seats:
        raise ValueError(
            "No matching team seat for "
            + ", ".join(f"seat:{s}" for s in sorted(missing_seats))
        )
    missing = exact.keys() - set(originals[:-1])
    if missing:
        raise ValueError(
            "No matching team model for " + ", ".join(sorted(missing))
        )
    known_clis = {c for c in row_clis[:-1] if c}
    missing_clis = by_cli.keys() - known_clis
    if missing_clis:
        raise ValueError(
            "No matching team CLI for "
            + ", ".join(f"cli:{c}" for c in sorted(missing_clis))
        )
    for kind, row, sname, old, cli in zip(
        row_kinds, rows, row_names, originals, row_clis, strict=True
    ):
        if kind == "review":
            continue
        target = None
        if sname and sname in by_seat:
            target = by_seat[sname]
        elif old in exact:
            target = exact[old]
        elif cli and cli in by_cli:
            target = by_cli[cli]
        elif fallback:
            target = fallback
        if target is None:
            continue
        new_cli, new_model = target
        effective_cli = new_cli or cli
        if new_cli and new_cli != cli:
            row["cli"] = new_cli
            template = CLI_DEFAULTS[new_cli]
            if kind in ("member", "native"):
                row["command"] = template["command"]
                if template["reasoning"]:
                    row["reasoning"] = template["reasoning"]
                elif kind == "native":
                    row["reasoning"] = ""
                else:
                    row.pop("reasoning", None)
            elif "reasoning" in row:
                row["reasoning"] = template["reasoning"]
        if effective_cli == "pi":
            new_model = new_model.removeprefix("deepseek/")
            if "/" in new_model:
                raise ValueError(
                    f"Invalid Pi model {new_model!r}; use a bare model ID or 'deepseek/<model>'"
                )
        row["model"] = new_model
        if (
            effective_cli == "claude"
            and new_model != old
            and isinstance(row.get("command"), str)
            and " --effort {reasoning}" in row["command"]
        ):
            row["command"] = row["command"].replace(" --effort {reasoning}", "")
            row["reasoning"] = ""
    if opening_seats:
        required_openings = set(opening_seats)
        for row in seats:
            sname = str(row.get("name") or "").strip()
            scli = str(row.get("cli") or "").strip()
            if sname in required_openings and scli not in OPENING_CLIS:
                raise ValueError(
                    f"Opening seat {sname!r} resolves to CLI {scli!r}, "
                    "but Rex opening delivery supports 'claude' or 'pi' only"
                )


def _opening_recipients(environment):
    config = getattr(environment, "config", None) or {}
    map_path = config.get("map")
    if not map_path:
        return ()
    try:
        replay = json.loads(Path(map_path).read_text())["replay"]
        members = replay["opening"]["members"]
    except (OSError, ValueError, KeyError, TypeError):
        return ()
    return tuple(m for m in members if isinstance(m, str) and m)


def trial_models(environment, review, dest):
    """Update only this trial's disposable lineup before any model can run."""
    raw = os.environ.get("TEAM_MODEL_REPLACEMENTS")
    raw = raw or "{}"
    override = (os.environ.get("TEAM_MODEL_OVERRIDE") or "").strip() or None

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
        override=override,
        opening_seats=_opening_recipients(environment),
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
    clis = {row["name"]: row["cli"] for row in seats}
    (dest / "model-routes.json").write_text(
        json.dumps({"seats": models, "clis": clis, "review": review["model"]}, indent=2) + "\n"
    )
    return {"GYM_REVIEW_MODEL": review["model"]}


def preserve(environment, logs):
    """Keep the push log and the seats' raw sessions. Either can be missing: what is graded is saved after this."""
    lane = environment.lane.id
    try:
        pushes = subprocess.run(
            ["docker", "exec", lane + "-forge", "cat", "/tmp/forge-updates.jsonl"], capture_output=True, timeout=12
        )
        if pushes.returncode == 0:
            (logs / "updates.jsonl").write_bytes(pushes.stdout)
    except subprocess.TimeoutExpired as error:
        (logs / "updates.error").write_text(str(error))
    # Raw session records stay private, outside the grader.
    program = Path(__file__).with_name("pack_sessions.py").read_text()
    sessions = logs / "native-sessions.tar"
    try:
        with sessions.open("wb") as stream:
            subprocess.run(
                ["docker", "exec", "-u", "agent", lane, "python3", "-I", "-c", program],
                stdout=stream,
                timeout=80,
                check=True,
            )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
        sessions.unlink(missing_ok=True)
        (logs / "native-sessions.error").write_text(f"{type(error).__name__} while packing the seats' sessions")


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
