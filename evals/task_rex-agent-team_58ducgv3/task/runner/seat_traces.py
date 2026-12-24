"""Turn one seat's ordered native sessions into a local Harbor trajectory."""

import asyncio
import hashlib
import json
import re
import sqlite3
import tarfile
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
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


def _fields(data):
    """Decode length-delimited and integer fields in Grok Build's session blobs."""
    fields = defaultdict(list)
    pos = 0

    def integer():
        nonlocal pos
        value = 0
        for shift in range(0, 64, 7):
            byte = data[pos]
            pos += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        raise ValueError("Invalid varint")

    while pos < len(data):
        field, wire = divmod(integer(), 8)
        if wire == 0:
            fields[field].append(integer())
        elif wire in (1, 2, 5):
            size = integer() if wire == 2 else (8 if wire == 1 else 4)
            if size > len(data) - pos:
                raise ValueError("Truncated field")
            if wire == 2:
                fields[field].append(data[pos : pos + size])
            pos += size
        else:
            raise ValueError("Unknown wire type")
    return fields


def recover_grok_times(path, sid, trace):
    """Fill omitted typed user times from this session's active input records only.

    A matched turn is still participant evidence. Never use a model call,
    session creation, or the later board write as a delivery timestamp.
    """
    try:
        times = defaultdict(list)
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("pragma trusted_schema=off")

            def blob(key):
                (row,) = db.execute(
                    "select value from cursorDiskKV where key=?",
                    ("agentKv:blob:" + key.hex(),),
                )
                if hashlib.sha256(row[0]).digest() != key:
                    raise ValueError("Mismatched session blob")
                return row[0]

            (row,) = db.execute(
                "select value from ItemTable where key='agentHost:sessionManifest'"
            )
            manifest = json.loads(row[0])
            if manifest["sessionId"] != sid:
                return
            root = _fields(blob(bytes.fromhex(manifest["latestRootBlobIdHex"])))
            # Root field 8 names the current history. Ignore abandoned branches.
            (history,) = root[8]
            for turn in _fields(blob(history))[1]:
                for key in _fields(turn)[1]:
                    record = blob(key)
                    if not record.startswith(b"\n"):
                        continue
                    fields = _fields(record)
                    if fields[4] != [1] or len(fields[1]) != 1:
                        continue
                    text = fields[1][0].decode()
                    if not text.startswith("[from "):
                        continue
                    # The input record must have a single unambiguous instant.
                    (ms,) = fields[25]
                    if fields[26] != [ms] or type(ms) is not int:
                        return
                    times[text].append(
                        datetime.fromtimestamp(ms / 1000, UTC).isoformat()
                    )
        inputs = defaultdict(list)
        for step in trace["steps"]:
            if step.get("source") == "user":
                inputs[step.get("message")].append(step)
        for text, stamps in times.items():
            matches = inputs[f"<user_query>\n{text}\n</user_query>"]
            if len(stamps) == len(matches) == 1 and matches[0].get("timestamp") is None:
                matches[0]["timestamp"] = stamps[0]
    except (
        sqlite3.Error,
        RecursionError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        AttributeError,
    ):
        # Older or incomplete stores still produce a useful untimed trajectory.
        return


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
                    if staged.name == "session.sqlite":
                        await asyncio.to_thread(recover_grok_times, staged, sid, trace)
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


def _contexts(row):
    """Recognize only native hook inputs. Tool output and quoted replies are not deliveries."""
    if row.get("isSidechain"):
        return []
    hook = row.get("attachment")
    if row.get("type") == "attachment" and isinstance(hook, dict):
        if (
            hook.get("type") == "hook_additional_context"
            and hook.get("hookEvent") in {"PreToolUse", "UserPromptSubmit"}
            and isinstance(hook.get("content"), list)
        ):
            return hook["content"]
    message = row.get("message")
    if (
        row.get("type") == "user"
        and row.get("promptSource") == "system"
        and row.get("origin")
        == {"kind": "task-notification", "producer": "session-task"}
        and isinstance(message, dict)
        and message.get("role") == "user"
        and isinstance(message.get("content"), str)
    ):
        match = re.fullmatch(
            r"<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n"
            r"<system-reminder>\nStop hook blocking error from command "
            r'"(?:Stop|SessionStart:startup|SessionStart:clear)": (.+)\n</system-reminder>',
            message["content"],
            re.S,
        )
        if match:
            return [match[1].removesuffix("\n")]
    return []


def _frames(transcript, sid):
    """Yield the exact frames a single native session received, including batched hooks."""
    for line in transcript:
        if b"[agent-team message " not in line:
            continue
        row = json.loads(line)
        if row.get("sessionId") != sid:
            continue
        for value in _contexts(row):
            if not isinstance(value, str):
                continue
            at = datetime.fromisoformat(row["timestamp"])
            if at.tzinfo:
                for frame in re.split(r"\n\n(?=\[agent-team message )", value):
                    yield at, frame


def typed_inputs(logs, launches, owners, rows):
    """Match a unique Rex typed line to a user input in its recipient's ATIF."""
    expected = defaultdict(list)
    for row in rows:
        body = row["body"]
        seat, sender = body.get("to"), body.get("from")
        if (
            seat in launches
            and sender in launches
            and sender != seat
            and body.get("text")
            and type(row.get("n")) is int
        ):
            expected[seat, f"[from {sender}] {body['text']}"].append(row)
    hits = defaultdict(list)
    for seat in sorted({key[0] for key in expected}):
        path = logs / seat / "trajectory.json"
        if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
            continue
        trajectory = json.loads(path.read_bytes())
        if trajectory.get("extra", {}).get("seat") != seat:
            continue
        for step in trajectory.get("steps", []):
            sid = (step.get("extra") or {}).get(
                "native_session", trajectory.get("session_id")
            )
            text = step.get("message")
            if (
                step.get("source") != "user"
                or owners.get(sid) != seat
                or not isinstance(text, str)
            ):
                continue
            # Some CLI converters wrap a user turn with settings. Ignore only
            # that envelope, never search arbitrary output for quoted messages.
            wrapper = re.fullmatch(
                r"<USER_REQUEST>\n(.+?)\n</USER_REQUEST>(?:\n<ADDITIONAL_METADATA>.*)?",
                text,
                re.S,
            )
            if wrapper:
                text = wrapper[1]
            elif text.startswith("<user_query>\n") and text.endswith("\n</user_query>"):
                text = text.removeprefix("<user_query>\n").removesuffix(
                    "\n</user_query>"
                )
            key = (seat, text)
            if key not in expected or len(expected[key]) != 1:
                continue
            row = expected[key][0]
            sender = row["body"]["from"]
            # Some ATIF adapters omit turn times. A unique input still belongs
            # in the unscored report. Never substitute the board's later time.
            at = None
            if step.get("timestamp") is not None:
                try:
                    at = datetime.fromisoformat(step["timestamp"])
                except (ValueError, TypeError):
                    continue
                if not at.tzinfo or any(
                    at < datetime.fromisoformat(launches[name]["launch_utc"])
                    for name in (sender, seat)
                ):
                    continue
            hits[key].append(
                dict(
                    authenticated=False,
                    session=sid,
                    seat=seat,
                    source=sender,
                    message=f"board-{row['n']}",
                    at=at.timestamp() if at else None,
                    kind="typed_input",
                    transport="typed",
                )
            )
    return [items[0] for items in hits.values() if len(items) == 1]


def inspect_deliveries(logs, lineup, launches):
    """Correlate unique native inbox frames for diagnostics, never for authenticated scoring.

    The lane owns its transcripts. A real hook frame carries the short message
    id even when conversion drops the attachment. The board time is logged
    *after* delivery verification and cannot stand in for the send time.
    """
    native = logs / "native"
    owners = dict(
        (sid, seat)
        for seat, sid in sessions(
            (native / "sessions.jsonl").read_text(), lineup, launches
        )
    )
    typed = []
    rows = defaultdict(list)
    for raw in (native / "messages.jsonl").read_text().splitlines():
        row = json.loads(raw)
        if row.get("team") != lineup or row.get("run_id") != "probe":
            continue
        body = row["body"]
        mid = re.match(r"message ([a-f0-9]{8}), ", body["how"])
        if mid:
            rows[mid[1]].append(body)
        elif body["how"].startswith("typed,"):
            typed.append(row)
    expected = {}
    for mid, candidates in rows.items():
        if len(candidates) != 1:
            continue
        body = candidates[0]
        sender, recipient = body["from"], body["to"]
        if (
            sender not in launches
            or recipient not in launches
            or sender == recipient
            or not body["text"]
        ):
            continue
        frame = f"[agent-team message {mid}] from {sender} to {recipient}:\n[from {sender}] {body['text']}"
        expected[frame] = (mid, sender, recipient)
    hits = defaultdict(list)
    counts = defaultdict(int)
    with tarfile.open(logs / "native-sessions.tar", "r|") as archive:
        for member in archive:
            path = Path(member.name)
            sid = path.stem
            if (
                not member.isfile()
                or sid not in owners
                or path.parts[:-2] != (".claude", "projects")
                or path.suffix != ".jsonl"
            ):
                continue
            counts[sid] += 1
            seat = owners[sid]
            with archive.extractfile(member) as transcript:
                for at, frame in _frames(transcript, sid):
                    if frame not in expected:
                        continue
                    mid, sender, recipient = expected[frame]
                    if recipient != seat or any(
                        at < datetime.fromisoformat(launches[name]["launch_utc"])
                        for name in (sender, seat)
                    ):
                        continue
                    hits[mid].append(
                        dict(
                            authenticated=False,
                            session=sid,
                            seat=seat,
                            source=sender,
                            message=mid,
                            at=at.timestamp(),
                            kind="native_hook_context",
                            transport="inbox",
                        )
                    )
    return typed_inputs(logs, launches, owners, typed) + [
        items[0]
        for items in hits.values()
        if len(items) == 1 and counts[items[0]["session"]] == 1
    ]
