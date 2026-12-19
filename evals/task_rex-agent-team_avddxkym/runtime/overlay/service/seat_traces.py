"""Turn one seat's ordered native sessions into a local Harbor trajectory."""

import asyncio
from collections import defaultdict
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory


# A session key belongs to one seat, even when several seats share a home and CLI.
# Only the layouts vary by CLI. Model and credential routing never select a parser.
LAYOUTS = {
    "claude": (
        ".claude/projects",
        "*/{sid}.jsonl",
        "sessions/projects/lane/session.jsonl",
    ),
    "codex": (
        ".codex/sessions",
        "**/rollout-*-{sid}.jsonl",
        "sessions/rollout-{sid}.jsonl",
    ),
    "agy": (
        ".gemini/antigravity-cli/brain",
        "{sid}/.system_generated/logs/transcript_full.jsonl",
        "antigravity-cli.trajectory.jsonl",
    ),
    # This lane's cursor-agent launches Grok Build. Require its actual database.
    "cursor-agent": (
        ".grok/agent-host/sessions",
        "{sid}/session.sqlite",
        "home/.grok/agent-host/sessions/{sid}/session.sqlite",
    ),
    "pi": (
        ".pi/agent/sessions",
        "*/*{sid}.jsonl",
        "home/.pi/agent/sessions/lane/{sid}.jsonl",
    ),
}


def convert(cli, model, sid, root):
    """Run the same installed-agent converters TeamAgent uses after a trial."""
    from harbor.models.agent.context import AgentContext
    from team_harness.harbor import interactive
    from team_harness.harbor.agent import installer

    if cli in {"pi", "cursor-agent"}:
        trace = interactive.convert(root, model)
        return trace.to_json_dict() if trace else None
    adapter = installer(cli)(logs_dir=root, model_name=model)
    if cli == "agy":
        adapter.session_id = sid
    adapter.populate_context_post_run(AgentContext())
    output = root / "trajectory.json"
    return json.loads(output.read_text()) if output.is_file() else None


def sessions(raw, lineup, launches, issues=None):
    """Ignore unrelated runs. Never guess the owner of an ambiguous session."""
    matches = defaultdict(set)
    for line in raw.splitlines():
        row = json.loads(line)
        if (
            not isinstance(row, dict)
            or row.get("team") != lineup
            or row.get("run_id") != "probe"
        ):
            continue
        seat, sid = row.get("seat"), row.get("session_id")
        if (
            isinstance(seat, str)
            and seat in launches
            and isinstance(sid, str)
            and re.fullmatch(r"[a-zA-Z0-9_-]+", sid)
        ):
            matches[sid].add(seat)
    for sid, owners in matches.items():
        if len(owners) == 1:
            yield next(iter(owners)), sid
        elif issues is not None:
            issues[sid] = "ambiguous seat ownership"


def combine(parts, trial, seat):
    """Preserve session boundaries. Each dispatch can start a new CLI session."""
    from harbor.models.trajectories.trajectory import Trajectory

    if len(parts) == 1:
        data = parts[0][1]
    else:
        steps = []
        for sid, part in parts:
            for step in part["steps"]:
                steps.append(
                    {
                        **step,
                        "step_id": len(steps) + 1,
                        "extra": {**(step.get("extra") or {}), "native_session": sid},
                    }
                )
        data = dict(
            schema_version="ATIF-v1.7",
            session_id=f"{trial}-{seat}",
            agent=parts[0][1]["agent"],
            steps=steps,
        )
    data["extra"] = {
        **(data.get("extra") or {}),
        "seat": seat,
        "native_sessions": len(parts),
    }
    return Trajectory.model_validate(data).to_json_dict()


async def collect(lane, logs, lineup, launches):
    """Read fresh lane logs via the harness file transport, separate from board claims."""
    index = logs / "native/sessions.jsonl"
    if not index.is_file():
        return {"sessions": "missing ledger"}
    issues = {}
    parts = defaultdict(list)
    try:
        owners = list(sessions(index.read_text(), lineup, launches, issues))
    except (ValueError, RecursionError, OSError):
        return {"sessions": "invalid ledger"}
    with TemporaryDirectory() as temp:
        scratch = Path(temp)
        for cli, (source, pattern, target) in LAYOUTS.items():
            selected = [
                (name, sid) for name, sid in owners if launches[name]["cli"] == cli
            ]
            if not selected:
                continue
            home = scratch / cli
            try:
                await lane.download("/home/agent/" + source, home)
            except Exception as error:
                issues[cli] = type(error).__name__
                continue
            for name, sid in selected:
                if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                    continue
                try:
                    paths = [
                        p
                        for p in home.glob(pattern.format(sid=sid))
                        if p.is_file() and not p.is_symlink()
                    ]
                    if len(paths) != 1:
                        issues[sid] = "missing or ambiguous transcript"
                        continue
                    root = scratch / "convert" / sid
                    staged = root / target.format(sid=sid)
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    paths[0].rename(staged)
                    if staged.name == "session.sqlite":
                        for suffix in ("-wal", "-shm"):
                            sidecar = paths[0].with_name(staged.name + suffix)
                            if sidecar.is_file() and not sidecar.is_symlink():
                                sidecar.rename(staged.with_name(sidecar.name))
                    trace = await asyncio.to_thread(
                        convert, cli, launches[name]["model"], sid, root
                    )
                    if not trace or not trace.get("steps"):
                        issues[sid] = "empty conversion"
                        continue
                    parts[name].append((sid, trace))
                except Exception as error:
                    issues[sid] = type(error).__name__
        for name, records in parts.items():
            path = logs / name / "trajectory.json"
            if path.parent.is_symlink() or path.exists():
                continue
            try:
                data = combine(records, logs.parent.name, name)
                path.parent.mkdir(mode=0o700, exist_ok=True)
                encoded = json.dumps(data, allow_nan=False) + "\n"
                with path.open("x") as out:
                    out.write(encoded)
            except Exception as error:
                issues[name] = type(error).__name__
    for name, sid in owners:
        if launches[name]["cli"] not in LAYOUTS:
            issues[sid] = "no native transcript layout for this CLI"
    return issues
