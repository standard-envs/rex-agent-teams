"""Join trusted command observations to the native board and inbox, outside the lane."""

import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import re
from datetime import datetime


# Use the existing native status read allowance for the cursor on the same ledger.
BOARD_READ_SECONDS = 15


def linked_trees(raw, at):
    """Keep linked Git branches only. A removed worktree need not survive teardown."""
    trees = []
    for block in raw.split("\0\0")[1:]:  # The first record is the main checkout.
        if not block:
            continue
        fields = [field.partition(" ") for field in block.split("\0")]
        values = {key: value for key, _, value in fields}
        if len(fields) != len(values) or values.keys() - {"worktree", "HEAD", "branch", "locked"}:
            continue
        path, head = values.get("worktree", ""), values.get("HEAD", "")
        ref = values.get("branch", "")
        if (path.startswith("/") and re.fullmatch("[0-9a-f]{40}", head)
                and head != "0" * 40 and ref.startswith("refs/heads/") and ref[11:]):
            trees.append(dict(source="peer", action="worktree", registered=True,
                              at=at, branch=ref[11:], head=head,
                              worktree=hashlib.sha256(path.encode()).hexdigest()))
    return trees


async def observe_trees(lane, trees):
    """Retain the most recent observation per tree and branch, even after cleanup."""
    try:
        result = await lane.exec(
            "/usr/bin/git -C /workspace -c core.fsmonitor=false worktree list --porcelain -z",
            user="agent", timeout_sec=15,
        )
        if not result.ok or not result.stdout.startswith("worktree /") or "\0" not in result.stdout:
            return False
        # A pending Git query cannot attest to an earlier state.
        at = datetime.now().timestamp()
        for row in linked_trees(result.stdout, at):
            trees[row["worktree"], row["branch"]] = row
        return True
    except Exception:
        # The supervisor reports a gap without interrupting the participants.
        return False


async def consume_events(environment, reader, trees):
    """Read Git on a registration edge, never on a timer or a self-report alone."""
    if not hasattr(environment, 'startup_worktrees'):
        environment.startup_worktrees = trees, 0
    while True:
        # Keep the outstanding read visible through EOF, cancellation and errors.
        # A completed sample or a clean finish releases only this read's gap.
        _, missed = environment.startup_worktrees
        environment.startup_worktrees = trees, missed + 1
        event = await reader.readline()
        if event == b"finish\n":
            environment.startup_worktrees = trees, missed
            return
        if event == b"missed\n":
            continue
        if event != b"registration\n":
            raise RuntimeError("Native board event stream interrupted")
        if await observe_trees(environment.lane, trees):
            environment.startup_worktrees = trees, missed


@asynccontextmanager
async def lane_reader(environment, script, *args):
    """Keep a lane listener attached only for the lifetime of its host reader."""
    from pathlib import Path

    program = Path(__file__).with_name(script).read_text()
    proc = await asyncio.create_subprocess_exec(
        "docker", "exec", "-i", "-u", "agent", environment.lane.id,
        "python3", "-I", "-u", "-c", program, *args,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        yield proc.stdout
    finally:
        proc.stdin.close()
        # Normally the lane exits on EOF. During cancellation also release
        # the local docker client if its transport has stopped responding.
        if asyncio.current_task().cancelling() and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()


async def board_monitor(environment, armed):
    """Observe native board writes from launch through sign-off."""
    async with lane_reader(
        environment, "board_events.py", environment.native_lineup, str(BOARD_READ_SECONDS)
    ) as reader:
        # This handshake runs inside Harbor's agent setup deadline. Cancellation
        # closes stdin, kills the stalled Docker client and waits for it below.
        if await reader.readline() != b"ready\n":
            raise RuntimeError("Could not attach native board event stream")
        armed.set_result(None)
        trees = {}
        while True:
            await consume_events(environment, reader, trees)
            if await signed_off(environment):
                return


async def wait_for_clients(environment, expected):
    """Stay within Harbor setup and retain the last safe diagnosis on cancellation."""
    async with lane_reader(environment, "client_health.py", json.dumps(expected)) as reader:
        async for line in reader:
            issues = json.loads(line)
            if issues == {}:
                return
            environment._ledger(event="native_clients_pending", issues=issues)
    raise RuntimeError("Native client checks ended before readiness. See sandbox-ledger.jsonl.")


async def signed_off(environment):
    """Only the native, lineup-scoped PostgreSQL note proves completion."""
    from launch import completion_query

    result = await environment.lane.exec(
        completion_query(environment.native_lineup), user="agent", timeout_sec=BOARD_READ_SECONDS
    )
    if not result.ok or result.stdout.strip() not in ("0", "1"):
        raise RuntimeError("Could not inspect native lane status")
    return result.stdout.strip() == "1"


@asynccontextmanager
async def observe_startup(environment):
    """Arm before the opening, handing the live observer to supervision without a gap."""
    armed = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(board_monitor(environment, armed))
    environment.board_observer = task
    try:
        await asyncio.wait([task, armed], return_when=asyncio.FIRST_COMPLETED)
        if task.done():
            task.result()
        yield
        if task.done():
            task.result()
    except BaseException:
        await stop_observer(environment)
        raise


async def stop_observer(environment):
    """Release the event reader on startup failure, cancellation or sign-off."""
    task = getattr(environment, "board_observer", None)
    if task is not None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        environment.board_observer = None


async def stop_rule(environment):
    """Return once the task's own rule says it is done. Without that, sign-off or the time limit ends it."""
    async with lane_reader(
        environment, "done_rule.py", environment.native_lineup, environment.config["done"]
    ) as reader:
        if await reader.readline() == b"done\n":
            return
    environment._ledger(event="stop_rule_lost")
    await asyncio.Event().wait()


async def wait_for_signoff(environment, *workers, rule=None):
    """Wake on sign-off, the task's stop rule or worker exit, and say which ended the run.
    Propagate background failures immediately."""
    observer = getattr(environment, "board_observer", None)
    if observer is None:
        if await signed_off(environment):
            return "sign-off"
        raise RuntimeError("Missing native board event stream")
    pending = {observer, *(job for job in (rule, *workers) if job)}
    while pending:
        finished, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for job in finished:
            job.result()
        if observer in finished:
            return "sign-off"
        if rule in finished:
            return "stop rule"


def startup_samples(environment):
    """Missing observer state is an evidence gap."""
    return getattr(environment, "startup_worktrees", ({}, 1))


def seal(run_id, board, inbox, observations):
    """Only an operator-observed delivery can attest a read. Never trust the ledger alone."""
    if (
        not run_id
        or not observations
        or len(board) != len(observations)
        or len(inbox) != len(board)
    ):
        raise ValueError("Incomplete observation window")
    events = []
    seen = set()
    for row, (sender, recipient, body) in zip(board, observations, strict=True):
        match = re.fullmatch(r"message ([a-f0-9]+), (?:delivered|read)", row["how"])
        if not match or (row["from"], row["to"], row["text"]) != (
            sender,
            recipient,
            body,
        ):
            raise ValueError("Unobserved board message")
        matches = [m for m in inbox if m["id"].startswith(match[1])]
        if len(matches) != 1 or matches[0]["id"] in seen:
            raise ValueError("Missing, ambiguous or replayed receipt")
        seen.add(matches[0]["id"])
        msg = matches[0]
        if (msg["from"], msg["to"], msg["body"]) != (
            sender,
            recipient,
            f"[from {sender}] {body}",
        ) or msg["state"] not in {"delivered", "read"}:
            raise ValueError("Inbox does not match observed wait")
        sent, read = (
            datetime.fromisoformat(msg[k]) for k in ("created_at", "delivered_at")
        )
        if not sent.tzinfo or not read.tzinfo or read < sent:
            raise ValueError("Invalid delivery times")
        common = dict(channel="team", run_id=run_id, authenticated=True)
        events.append(
            dict(
                common,
                action="send",
                at=sent.timestamp(),
                seat=sender,
                recipient=recipient,
                accepted=True,
                text=body,
                id=msg["id"],
            )
        )
        events.append(
            dict(
                common,
                action="receive",
                at=read.timestamp(),
                seat=recipient,
                source=sender,
                message=msg["id"],
                transport="wait",
                result="ok",
            )
        )
    return dict(sealed=True, run_id=run_id, events=events)


def _observation(stream, row):
    """Label service observations without changing native correlation keys."""
    if stream not in {"changes", "validation"} or "id" in row or not row.get("action"):
        return row
    # Retried publication of the same observation must not look like a new event.
    payload = json.dumps(
        [stream, row], sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return dict(row, id="obs-" + hashlib.sha256(payload.encode()).hexdigest()[:32])


async def publish(hub, run_id, record=None, packets=None, *, claims=None, roster=None):
    """Commit the seal last. Explicitly distinguish unknown receipts from an empty window."""
    if not run_id or (
        record is not None
        and (record.get("run_id") != run_id or record.get("sealed") is not True)
    ):
        raise ValueError("Refusing cross-trial evidence")
    if record is not None and (
        not isinstance(record.get("events"), list)
        or any(
            row.get("run_id") != run_id or row.get("authenticated") is not True
            for row in record["events"]
        )
    ):
        raise ValueError("Invalid receipt window")
    dest = "/run/rex-observer/"
    streams = {}
    for name, rows in (packets or {}).items():
        rows = list(rows)
        if name not in {"identity", "coordination", "changes", "validation"} or any(
            row.get("run_id") != run_id or row.get("authenticated") is not True
            for row in rows
        ):
            raise ValueError("Invalid operator projection")
        streams[name] = [_observation(name, row) for row in rows]
    await hub.write_file(dest + "run_id", run_id.encode(), mode=0o600)
    if claims:
        # This file is private input to the collector. Never merge claims into
        # the seal, receipt pairs, or any authenticated observation stream.
        report = {
            "run_id": run_id,
            **{
                k: claims[k]
                for k in ("messages", "board", "hook_contexts", "recipient_inputs")
                if k in claims
            },
        }
        await hub.write_file(
            dest + "board-claims.json", json.dumps(report).encode(), mode=0o600
        )
    for name, rows in streams.items():
        packet = {"run_id": run_id, "sealed": True, "events": rows}
        await hub.write_file(
            dest + name + ".json", json.dumps(packet).encode(), mode=0o600
        )
    # No list means we cannot attest a complete wait window. Never reuse a smoke exchange.
    seal = (
        record
        if record is not None
        else {"run_id": run_id, "sealed": True, "wait_gap": True}
    )
    if roster is not None:
        seal = dict(seal, roster=roster)
    await hub.write_file(dest + "seal.json", json.dumps(seal).encode(), mode=0o600)


def ci_events(run, pr, key, row, *, ticket=None, suites=()):
    """Project one CI report for both the private authoring control and the live watcher."""
    rows = []
    head = row["head"]
    common = dict(
        run_id=run,
        seat="service",
        session=f"ci-{run}-{pr}-{key}",
        authenticated=True,
        pr=int(pr),
        head=head,
    )
    if "update" in row:
        common["event"] = row["update"]["event"]
    for job, item in row["ci"].items():
        rows.append(
            dict(
                common,
                source="isolated-ci",
                action="check",
                at=row["at"],
                job=job,
                result="success" if item["passed"] else "failure",
            )
        )
    if "update" not in row:
        return rows
    change = row["update"]
    # Keep the individual results. Only a linked post-receive job
    # can attest the complete suite on this revision.
    if (
        key != change["event"]
        or change["head"] != head
        or str(row.get("pr", pr)) != pr
        or not change["at"] <= row["delivery"] <= row["started"] <= row["at"]
    ):
        return rows
    common.update(
        ticket=ticket,
        branch=change["branch"],
        request=change["event"],  # One dispatch per accepted ref update.
    )
    rows.append(
        dict(
            common,
            source="forge",
            action="update",
            prior=change["prior"],
            at=change["at"],
        )
    )
    rows.append(
        dict(
            common,
            source="forge",
            action="deliver",
            service="ci",
            trigger="synchronize",
            at=row["delivery"],
        )
    )
    if not suites and not row["ci"]:
        return rows  # No suite to run: the push went straight to review.
    passed = row["state"] == "success"
    rows.append(
        dict(
            common,
            source="ci",
            action="start",
            job=key,
            checkout=head,
            at=row["started"],
        )
    )
    rows.append(
        dict(
            common,
            source="ci",
            action="finish",
            job=key,
            status=row["state"],
            exit=0 if passed else 1,
            skipped=False,
            at=row["at"],
        )
    )
    complete = bool(suites) and set(row["ci"]) == set(suites)
    green = (
        complete
        and passed
        and all(item["passed"] is True for item in row["ci"].values())
    )
    summary = dict(
        common,
        source="ci",
        action="ci",
        job=key,
        trigger="post-receive",
        revision=head,
        start=row["started"],
        at=row["at"],
        count=len(row["ci"]),
        complete=complete,
        result="success" if green else "failure",
    )
    if change.get("base"):
        summary["base"] = change["base"]
    rows.append(summary)
    return rows


async def collector_controls(lead, worker):
    """Return private collector inputs from the actual publisher. Never write to a lane."""

    class Capture(dict):
        """Keep the publisher's control files in memory for verifier tests."""

        async def write_file(self, path, data, *, mode):
            """Capture one publication using the same interface as the live hub."""
            self[path] = data

    run = "collector-control"
    # Short excerpts can invert the meaning of a handoff.
    text = (
        "Check the current base before starting. "
        + "More context. " * 320
        + "Correction. Hold the change until review."
    )
    sent = "2026-01-01T00:00:00+00:00"
    message = {"from": lead, "to": worker, "text": text}
    record = seal(
        run,
        [{**message, "how": "message abcd, delivered"}],
        [
            {
                "from": lead,
                "to": worker,
                "id": "abcd1234",
                "state": "read",
                "body": f"[from {lead}] {text}",
                "created_at": sent,
                "delivered_at": "2026-01-01T00:00:01+00:00",
            }
        ],
        [(lead, worker, text)],
    )
    observed, claims, other = Capture(), Capture(), Capture()
    await publish(
        observed, run, record, roster={"lead": lead, "members": [lead, worker]}
    )
    await publish(claims, run, claims={"messages": [{**message, "utc": sent}]})
    await publish(other, "different-control")
    stale = {
        path: other[path] if path.endswith("/run_id") else data
        for path, data in observed.items()
    }

    # The live launcher passes service packets independently of native waits.
    # Keep the CI shape in sync with Watcher.events through the staging test.
    async def service_capture(identity):
        """Collect an isolated publication for the supplied trial identity."""
        head, base = "e" * 40, "a" * 40
        fields = dict(run_id=identity, authenticated=True, pr=7, head=head)
        update = dict(
            at=1767225600,
            head=head,
            base=base,
            branch="feature",
            prior="b" * 40,
            event="push-id",
        )
        report = dict(
            head=head,
            at=1767225604,
            ci={"build": {"passed": True}},
            state="success",
            update=update,
            delivery=1767225601,
            started=1767225602,
        )
        checks = ci_events(
            identity, "7", update["event"], report, ticket="T-1", suites=["build"]
        )
        snapshot = dict(
            fields,
            seat="observer",
            session=f"peer-{identity}-7",
            source="peer",
            action="snapshot",
            kind="final",
            at=1767225605,
            ticket="T-1",
            branch="feature",
            remote=head,
            api=head,
            main=base,
            base=base,
            ancestor=True,
            mergeable=True,
            exit=0,
            state="OPEN",
        )
        output = Capture()
        await publish(
            output, identity, packets={"validation": checks, "changes": [snapshot]}
        )
        return output

    services = await service_capture(run)
    mixed = await service_capture("different-control")
    for path in services:
        if path.endswith(("/run_id", "/seal.json")):
            mixed[path] = services[path]
    return {
        "observed": observed,
        "claims_only": claims,
        "wrong_run": stale,
        "empty": {},
        "services": services,
        "wrong_service_run": mixed,
    }
