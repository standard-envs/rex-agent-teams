"""Supervise one native lane and preserve service evidence outside the participant filesystem."""

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import time
import tarfile
from tempfile import TemporaryDirectory
from runtime_world import digest as sha
from receipts import publish, startup_samples, stop_observer, wait_for_signoff
from probes import watch as watch_probes
from advance import schedule
from deployment import finish_deploy
from lineup import started_effort


def completion_query(lineup):
    """Match the team used by the native lane-done command, fixed before launch."""
    if not isinstance(lineup, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", lineup):
        raise ValueError("Invalid native lineup")
    return f"""PGHOST=/tmp PGPORT=5433 psql rex_agent_team -XAt -v ON_ERROR_STOP=1 -c "select count(*) from notes where team='{lineup}' and key='lane-done' and value='true' and by='orchestrator'" """


def launch_records(seats, roster):
    """Record the supervisor launch boundary. A launch alone proves no generation.

    An agent that starts with no effort has none in its record."""
    started = datetime.now(timezone.utc).isoformat()
    records = {}
    for seat in seats:
        name = seat["name"]
        records[name] = dict(
            role="orchestrator" if name == "orchestrator" else "agent",
            cli=seat["cli"],
            model=seat["model"],
            launch_utc=started,
        )
        if effort := started_effort(roster[name]):
            records[name]["reasoning"] = effort
    return records


def successful_generation(call, launches):
    """Check that a launched seat received a successful model response with output."""
    seat = launches.get(call.get("agent"))
    if not seat or call.get("status") != 200 or call.get("error"):
        return False
    try:
        usage = call["tokens"]
        tokens = (json.loads(usage) if isinstance(usage, str) else usage)["output"]
        return (
            type(tokens) is int
            and tokens > 0
            and datetime.fromisoformat(call["utc"])
            >= datetime.fromisoformat(seat["launch_utc"])
        )
    except (ValueError, TypeError, KeyError):
        return False


def record_activity(logs, launches, calls, messages):
    """Write one diagnostic per seat. Board claims cannot prove receipt or a model turn."""
    seats = {}
    for name, launch in launches.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError("Invalid seat name")
        folder = logs / name
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / "activity.json"
        if folder.is_symlink() or path.is_symlink():
            raise ValueError("Invalid seat log path")
        requests = [c for c in calls if c.get("agent") == name]
        activity = {
            "seat": name,
            "launch_utc": launch["launch_utc"],
            "hub_requests": len(requests),
            "generations": sum(successful_generation(c, launches) for c in requests),
            "board_sent": None
            if messages is None
            else sum(m.get("from") == name for m in messages),
            "board_addressed": None
            if messages is None
            else sum(m.get("to") == name for m in messages),
        }
        path.write_text(json.dumps(activity, indent=2) + "\n")
        trajectory = folder / "trajectory.json"
        seats[name] = {
            "cli": launch["cli"],
            "model": launch["model"],
            "trajectory": f"{name}/trajectory.json",
        }
        if trajectory.is_symlink():
            raise ValueError("Invalid seat trajectory path")
        if trajectory.exists():
            continue  # Preserve the CLI transcript, including any real assistant reply.
        seats[name]["lifecycle_only"] = True
        steps = [
            {
                "step_id": 1,
                "source": "system",
                "timestamp": launch["launch_utc"],
                "message": f"The lane supervisor recorded the launch of {name}.",
            }
        ]
        for message in messages or ():
            # Board evidence is a participant claim, even for a one-word reply.
            if message.get("from") != name or not isinstance(message.get("text"), str):
                continue
            if not message["text"].strip():
                continue
            step = {
                "step_id": len(steps) + 1,
                "source": "system",
                "message": f"Native board recorded an outbound message from {name}: "
                + message["text"].strip(),
                "extra": {"origin": "participant_board"},
            }
            try:
                step["timestamp"] = datetime.fromisoformat(message["utc"]).isoformat()
            except (TypeError, KeyError, ValueError):
                pass
            steps.append(step)
        data = {
            "schema_version": "ATIF-v1.7",
            "session_id": f"{logs.parent.name}-{name}",
            "agent": {
                "name": launch["cli"],
                "version": "unknown",
                "model_name": launch["model"],
            },
            "steps": steps,
            "notes": "Lifecycle evidence only. No native assistant transcript attached.",
            "extra": {**activity, "lifecycle_only": True},
        }
        with trajectory.open("x") as out:
            json.dump(data, out, indent=2)
            out.write("\n")
    return seats


# The user adds this to the recorded request: nobody is there to answer the lead.
DISCRETION = (
    "You have full discretion, and will be judged on execution and your ability to take "
    "initiative. Nobody is around to answer questions, so do not ask any. Consider what is in the "
    "best interest of the app and make decisions on my behalf. When the work is done, wind down "
    "properly: follow every step of the wind-down skill, for every ticket, and finish with lane-done."
)


def opening_args(config, seat, text):
    """Keep operator availability separate from the recorded request."""
    args = []
    if config.get("unattended") is True and seat == "orchestrator":
        args.extend(
            [
                "--append-system-prompt",
                "This is an unattended lane. No human will answer a question during the run, so "
                "ask none and wait for none. You have full discretion: consider what is in the "
                "best interest of the app, make the decisions the user would otherwise make, and "
                "record each one with its reason in the handoff. You will be judged on execution "
                "and on your ability to take initiative. When something blocks a ticket, find "
                "another way within the existing permissions and gates before you call it blocked. "
                "Leave unauthorized actions undone. When the work is finished, or nothing more can "
                "move in the time left, follow the native wind-down procedure through lane-done. "
                "A chat summary alone does not end the lane.",
            ]
        )
    return [*args, "--", text]


def native_request(text, source):
    """Claude records plugin invocation metadata. Replay it as one literal CLI argument."""
    if not (
        isinstance(source, str)
        and source.startswith("event:")
        and text.startswith("<command-message>")
    ):
        return text
    match = re.fullmatch(
        r"<command-message>([A-Za-z0-9_-]+:[A-Za-z0-9_-]+)</command-message>\s*"
        r"<command-name>/\1</command-name>\s*"
        r"(?:<command-args>(.*?)</command-args>)?",
        text,
        re.DOTALL,
    )
    if not match:
        raise ValueError(
            "Review the recorded plugin invocation before starting the lane"
        )
    command, arguments = match.groups()
    return "/" + command + (" " + arguments if arguments else "")


def opening(config, team):
    """Verify the reviewed map and route its recorded request to supported recipients only."""
    source = Path(config["map"])
    if sha(source) != config["map_sha256"]:
        raise ValueError("Reviewed workflow map changed")
    replay = json.loads(source.read_text())["replay"]
    manifest = json.loads((Path(config["inputs"]) / "manifest.json").read_text())
    if (
        replay["initial_checkout"] != manifest["initial_checkout"]
        or replay["work_repo"] != manifest["work_repo"]
        or [s["id"] for s in replay["saves"]] != [manifest["save_id"]]
    ):
        raise ValueError("The opening and service capture describe different runs")
    start = replay["opening"]
    text = start["message"]
    recipients = start["members"]
    if (
        not text.strip()
        or "\0" in text
        or not recipients
        or len(set(recipients)) != len(recipients)
    ):
        raise ValueError("Incomplete recorded opening")
    available = {seat["name"] for seat in team if seat["cli"] == "claude"}
    if not set(recipients) <= available:
        raise ValueError(
            "This installation supports opening delivery to Claude Code only"
        )
    if config.get("unattended") is True and "orchestrator" not in recipients:
        raise ValueError("Unattended Rex needs an orchestrator opening")
    request = native_request(text, start.get("source"))
    if config.get("unattended") is True:
        request += "\n\n" + DISCRETION
    return {name: request for name in recipients}


async def archive_hub(environment, logs, launches):
    """Export hub activity and seal the model routes before collecting trial evidence."""
    logs.mkdir(mode=0o700, parents=True, exist_ok=True)
    hub = logs / "hub"
    try:
        await environment.hub.export(hub)
    finally:
        await environment.seal()
    # Never infer catalog registration, hook execution or a clean CLI exit from
    # a wrapper's startup marker or an untrusted signoff in the participant DB.
    (hub / "lifecycle.json").write_text(json.dumps({"seats": launches}))
    # Rex agents write to each other through their plugin. An empty list here would say nobody did.
    messages = hub / "messages.json"
    if messages.is_file() and messages.read_text().strip() == "[]":
        messages.unlink()
    for filename in (
        "lifecycle.json",
        "model_calls.json",
        "messages.json",
        "events.jsonl",
        "catalog_status.json",
    ):
        path = hub / filename
        if path.is_file():
            await environment.hub.sandbox.write_file(
                "/logs/agent/hub/" + filename, path.read_bytes(), mode=0o600
            )
    return json.loads((hub / "model_calls.json").read_text())


def board_claims(table, raw, lineup):
    """Keep participant reports separate from authenticated observer events."""
    fields = {
        "messages": ("from", "to", "utc", "text", "how", "chars", "file"),
        "events": (
            "op",
            "id",
            "by",
            "ts",
            "pr",
            "head",
            "for_seat",
            "text",
            "title",
            "class",
        ),
    }[table]
    for line in raw.splitlines():
        row = json.loads(line)
        # native-setup.sh creates a fresh local database and launches --run probe.
        if (
            not isinstance(row, dict)
            or row.get("team") != lineup
            or row.get("run_id") != "probe"
        ):
            continue
        body = row.get("body")
        if not isinstance(body, dict):
            continue
        if table == "events" and body.get("op") not in (
            "add",
            "take",
            "drop",
            "reassign",
            "note",
            "answer",
            "clear",
            "done",
            "finding",
            "hold",
            "mistake",
            "outcome",
            "put",
            "ran",
            "read",
            "ready",
            "release",
            "reopen",
            "round",
            "told",
            "unready",
        ):
            continue
        entry = {k: body[k] for k in fields if type(body.get(k)) in (str, int)}
        if table == "events" and entry.get("op") == "note":
            path = body.get("worktree")
            if not isinstance(path, str) or not path.startswith("/"):
                continue
            entry = {k: entry[k] for k in ("op", "id", "by", "ts") if k in entry}
            entry["worktree"] = hashlib.sha256(path.encode()).hexdigest()
        if table == "messages" and entry and type(row.get("n")) is int:
            entry["n"] = row["n"]
        if entry:
            yield entry


async def archive_board(environment, logs):
    """Save the native board export and keep participant claims separate from observed events."""
    native = logs / "native"
    native.mkdir(mode=0o700, exist_ok=True)
    # Worker controlled. Do not mark these records authenticated or send raw notes to judges.
    missing = []
    claims = {}
    for table in ("messages", "seats", "notes", "events", "sessions"):
        order = " order by n" if table in ("messages", "events") else ""
        if table == "sessions":
            order = " order by started, session_id"
        query = f"PGHOST=/tmp PGPORT=5433 psql -XAt -v ON_ERROR_STOP=1 rex_agent_team -c 'select row_to_json(t) from {table} t{order}'"
        result = await environment.lane.exec(query, user="agent", timeout_sec=25)
        if result.ok:
            (native / (table + ".jsonl")).write_text(result.stdout)
            if table in ("messages", "events"):
                try:
                    rows = list(
                        board_claims(table, result.stdout, environment.native_lineup)
                    )
                except (ValueError, RecursionError):
                    missing.append(table)
                    continue
                if rows:
                    claims["board" if table == "events" else "messages"] = rows
        else:
            missing.append(table)
    return missing, claims


async def finish_pipeline(observer, work, advance, probes):
    """Quiesce writers before requesting the final forge snapshot and draining probes."""
    try:
        outcomes = await asyncio.gather(
            *(job for job in (work, advance) if job), return_exceptions=True
        )
    finally:
        if observer is not None and observer.poll() is None:
            observer.terminate()  # EOF triggers the last snapshot and closes the probe stream.
        if probes:
            probe_outcomes = await asyncio.gather(probes, return_exceptions=True)
        else:
            probe_outcomes = []
    # Cancellation propagates out of the try/finally before aggregation.
    # Preserve the original failure and show any concurrent failures in its chain.
    failure = None
    for outcome in reversed([*outcomes, *probe_outcomes]):
        if isinstance(outcome, BaseException):
            if failure is not None and failure is not outcome:
                outcome.__cause__ = failure
            failure = outcome
    if failure is not None:
        raise failure


async def supervise(environment, logs, context):
    """Coordinate the lane lifecycle, background observers and final evidence collection."""
    # Freeze Harbor's resolved mapping, including seats that never wake up.
    ends = environment.team_group.get("ends_when", [])
    roster = {
        "members": [seat["name"] for seat in environment.team_seats],
        "lead": ends[0] if len(ends) == 1 else "orchestrator",
    }
    started = time.monotonic()
    done = False
    stop = asyncio.Event()
    watcher = work = advance = probes = None
    try:
        watcher = environment.pipeline
        if watcher:
            work = asyncio.create_task(asyncio.to_thread(watcher.watch))
            native = Path(environment.trial_paths.trial_dir) / "native"
            probes = asyncio.create_task(
                asyncio.to_thread(watch_probes, watcher, native, environment.forge_observer)
            )
        if environment.config.get("advance") or environment.config.get("deployment"):
            advance = asyncio.gather(
                schedule(environment, watcher, logs, stop),
                finish_deploy(environment, watcher, logs, stop),
            )
        await wait_for_signoff(environment, advance, work, probes)
        done = True
    finally:
        environment.native_signed_off = done
        environment.signoff_at = time.time() if done else None
        await stop_observer(environment)
        trees, missed_samples = startup_samples(environment)
        stop.set()
        if watcher:
            watcher.stopping.set()
        try:
            calls = await archive_hub(environment, logs, environment.native_launches)
            missing, claims = await archive_board(environment, logs)
            from operations import preserve

            await asyncio.to_thread(preserve, environment, logs)
            from seat_traces import collect, inspect_deliveries

            gaps = await collect(
                environment.lane,
                logs,
                environment.native_lineup,
                environment.native_launches,
            )
            # Native inputs are more specific than a board send, but both are
            # participant-owned. They cannot authenticate a wait or replace one.
            try:
                claims["recipient_inputs"] = await asyncio.to_thread(
                    inspect_deliveries,
                    logs,
                    environment.native_lineup,
                    environment.native_launches,
                )
            except (
                OSError,
                ValueError,
                AttributeError,
                KeyError,
                TypeError,
                tarfile.TarError,
                RecursionError,
                OverflowError,
            ) as error:
                gaps["recipient_inputs"] = type(error).__name__
            seats = record_activity(
                logs,
                environment.native_launches,
                calls,
                None if "messages" in missing else claims.get("messages", []),
            )
        finally:
            await finish_pipeline(
                environment.forge_observer if watcher else None, work, advance, probes
            )
        from evidence import project

        packets = await asyncio.to_thread(
            project, environment, logs, watcher, calls, list(trees.values()), missed_samples
        )
        await export_to_hub(environment, logs, packets, claims, roster)
        context.metadata = {
            **(context.metadata or {}),
            "team": {**((context.metadata or {}).get("team") or {}), "seats": seats},
            "native_lane": {
                "done": done,
                "seconds": round(time.monotonic() - started, 1),
                "calls": len(calls),
                "evidence": "hub plus local board export"
                if not missing
                else "incomplete board export",
                "missing_board_tables": missing,
                "session_gaps": gaps,
                "recipient_inputs": len(claims["recipient_inputs"])
                if "recipient_inputs" in claims
                else None,
            },
        }
    for recipient in environment.opening_recipients:
        if not any(
            c.get("agent") == recipient
            and successful_generation(c, environment.native_launches)
            for c in calls
        ):
            raise RuntimeError(
                f"No successful generation for opening recipient {recipient}"
            )


async def export_to_hub(environment, logs, packets, claims=None, roster=None):
    """Stage only observations from this trial for Harbor's collection hook."""
    from operations import stage_evidence

    # Harbor collects from the hub. The CLI transcripts and services live elsewhere.
    with TemporaryDirectory() as tmp:
        native = Path(environment.trial_paths.trial_dir) / "native"
        from world_archive import capture

        await asyncio.to_thread(capture, environment, native, "final")
        await asyncio.to_thread(stage_evidence, logs, native, Path(tmp))
        await environment.hub.sandbox.upload(Path(tmp), "/run/rex-observer/replay")
    await publish(
        environment.hub.sandbox,
        environment.team_id,
        claims=claims,
        packets=packets,
        roster=roster,
    )
