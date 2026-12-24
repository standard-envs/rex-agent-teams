"""Exercise the native delivery paths in a disposable lane and preserve its verifier input.

The operator owns both shell commands and reads the actual hook output. Never
run this control against a measured team, or use its archive as model evidence.
"""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import runpy
import secrets
import tempfile
import tomllib

TASK = Path(__file__).resolve().parent
REHEARSE = runpy.run_path(str(TASK / "rehearse.py"))
COLLECTOR = runpy.run_path(str(TASK / "environment/grading/collect.py"))


def delivery(run, sender, recipient, text, board, message, frame):
    """Bind one operator-issued command to its board, inbox and observed wait result."""
    mid = message["id"]
    body = f"[from {sender}] {text}"
    if (
        not run
        or sender == recipient
        or not text.strip()
        or not re.fullmatch("[a-f0-9]{16}", mid)
        or board["how"]
        not in {f"message {mid[:8]}, delivered", f"message {mid[:8]}, read"}
        or (board["from"], board["to"], board["text"]) != (sender, recipient, text)
        or (message["from"], message["to"], message["body"])
        != (sender, recipient, body)
        or message.get("typed")
        or message["state"] not in {"delivered", "read"}
        or frame
        != f"[agent-team message {mid[:8]}] from {sender} to {recipient}:\n{body}"
    ):
        raise ValueError("Native delivery does not match command and recipient hook")
    sent, read = (
        datetime.fromisoformat(message[k]) for k in ("created_at", "delivered_at")
    )
    if not sent.tzinfo or not read.tzinfo or read < sent:
        raise ValueError("Invalid native delivery times")
    return receipt(
        run, sender, recipient, text, mid, "wait", sent.timestamp(), read.timestamp()
    )


def typed_delivery(run, sender, recipient, text, board, frame, sent, read):
    """Only a controlled process reading the submitted line confirms terminal delivery."""
    if (
        not run
        or not text.strip()
        or sender == recipient
        or not 0 < sent <= read
        or not board["how"].startswith("typed,")
        or (board["from"], board["to"], board["text"]) != (sender, recipient, text)
        or frame != f"[from {sender}] {text}"
    ):
        raise ValueError("Terminal input does not match the issued command")
    # Direct typing has no inbox ID. This control has one unique request per run.
    return receipt(run, sender, recipient, text, run + "-request", "typed", sent, read)


def receipt(run, sender, recipient, text, mid, transport, sent, read):
    """Both transports emit the same pair of independently observed events."""
    common = dict(channel="team", run_id=run, authenticated=True)
    return [
        dict(
            common,
            action="send",
            at=sent,
            seat=sender,
            recipient=recipient,
            accepted=True,
            text=text,
            id=mid,
        ),
        dict(
            common,
            action="receive",
            at=read,
            seat=recipient,
            source=sender,
            message=mid,
            transport=transport,
            result="ok",
        ),
    ]


ENVIRONMENT = """
set -euo pipefail
export PGHOST=/tmp PGPORT=5433 TEAM_RUNS_ROOT="$HOME/runs" TEAM_TRANSPORT=rex
export PATH="/opt/lane/plugin/bin:$PATH" PYTHONPATH=/opt/lane/plugin/scripts
export TEAM_RUN="$HOME/runs/$1"
cd "$HOME/workspace/$2"
shift 2
"""

# The shell panes take the inbox via the actual Claude hook. Rex discovery
# infers harnesses from tab prefixes, so use explicit mapped seat names here.
INIT = """
test ! -e "$TEAM_RUN"
python3 - "$@" <<'END'
import json, os, pathlib, rexcli, sys
name = pathlib.Path(os.environ["TEAM_RUN"]).name
lead, worker, cli = sys.argv[1:]
session, _, _ = rexcli.new_session(name, os.getcwd(), lead)
rexcli.new_tab(session, worker, os.getcwd(), command=["sh","-c",'cat > "$1"',"--","/tmp/"+name+".input"])
tabs = rexcli.tabs(session)
agents = {seat: dict(tab_title=seat, role=role, block=tabs[seat]["block_id"],
                     model="", command="claude" if seat == lead else cli)
          for seat, role in [(lead, "orchestrator"), (worker, "agent")]}
with open("/tmp/"+name+".json", "x") as f:
    json.dump(dict(run=name,transport="rex",session=session,agents=agents),f)
END
team init "$TEAM_RUN" --roster "/tmp/${TEAM_RUN##*/}.json" >/dev/null
"""

SEND = """
export TEAM_SEAT="$2"
frame="$TEAM_RUN/$2.wait"
python3 /opt/lane/plugin/scripts/inbox.py wait </dev/null 2>"$frame" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
result=$(TEAM_SEAT="$1" team send "$2" "$3" --from "$1")
echo "$result" >&2
[[ $result == *", delivered)" || $result == *", read)" ]]
wait "$pid" || test $? = 2
trap - EXIT
cat "$frame"
cat "$TEAM_RUN"/inbox/"$2"/*.json
"""


TYPE = """
date +%s.%N
TEAM_SEAT="$1" team send "$2" "$3" --from "$1" >&2 || test $? = 3
cat "/tmp/${TEAM_RUN##*/}.input"
date +%s.%N
"""


def exchange(lane, repo, run, lead, worker, cli):
    """Read a fresh Git fact between request and reply, without calling a model."""

    def shell(script, *args):
        return REHEARSE["docker"](
            "exec",
            "-u",
            "agent",
            "-i",
            lane,
            "bash",
            "-es",
            "--",
            run,
            repo,
            *args,
            data=(ENVIRONMENT + script).encode(),
        ).decode()

    shell(INIT, lead, worker, cli)
    request = f"Inspect HEAD and report its full revision for {run}."
    first = shell(SEND if cli == "claude" else TYPE, lead, worker, request)
    head = shell("git rev-parse --verify HEAD").strip()
    if not re.fullmatch("[a-f0-9]{40}", head):
        raise ValueError("Worker could not identify HEAD")
    reply = f"The opening checkout for {run} is at {head}."
    second = shell(SEND, worker, lead, reply)
    rows = shell('cat "$TEAM_RUN/messages.jsonl"').splitlines()
    events, observations = [], []
    for row, (sender, recipient, text, output) in zip(
        rows,
        [(lead, worker, request, first), (worker, lead, reply, second)],
        strict=True,
    ):
        board = json.loads(row)
        if recipient == worker and cli != "claude":
            sent, frame, read = output.splitlines()
            pair = typed_delivery(
                run, sender, recipient, text, board, frame, float(sent), float(read)
            )
            observations.append(dict(board=board, typed=frame))
        else:
            frame, raw = output.rstrip("\n").rsplit("\n", 1)
            message = json.loads(raw)
            pair = delivery(run, sender, recipient, text, board, message, frame)
            observations.append(dict(board=board, inbox=message, wait=frame))
        if events and (
            events[1]["at"] > pair[0]["at"] or events[0]["id"] == pair[0]["id"]
        ):
            raise ValueError("Replayed or out-of-order reply")
        events.extend(pair)
    return events, observations


def capture(lane, repo, destination, worker=None):
    """Package a dedicated two-seat control through the real Harbor collector."""
    team = tomllib.loads((TASK / "task.toml").read_text())["metadata"]["team"]
    (lead,) = team["ends_when"]
    roster = {"lead": lead, "members": [row["name"] for row in team["members"]]}
    names = COLLECTOR["roster_members"](roster)
    if worker is None:
        worker = next(name for name in names if name != lead)
    if worker not in names or worker == lead:
        raise ValueError("Select a worker from the configured roster")
    cli = next(row["cli"] for row in team["members"] if row["name"] == worker)
    run = "control-" + secrets.token_hex(12)
    events, observations = exchange(lane, repo, run, lead, worker, cli)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        observer = root / "run/rex-observer"
        support = observer / "replay"
        agent = support / "agent"
        agent.mkdir(parents=True)
        (observer / "run_id").write_text(run)
        streams = {key: [] for key in COLLECTOR["STREAMS"]}
        streams["coordination"] = events
        (agent / "operator-projection.json").write_text(json.dumps(streams))
        (agent / "transport-control.json").write_text(
            json.dumps(dict(run_id=run, observations=observations))
        )
        for name, rows in (streams | {"seal": []}).items():
            packet = dict(run_id=run, sealed=True, events=rows)
            if name == "seal":
                packet["roster"] = roster
            (observer / (name + ".json")).write_text(json.dumps(packet))
        COLLECTOR["collect"](root)
        packets = root / "logs/artifacts"
        data = json.loads((packets / "coordination.json").read_bytes())
        if len(data["receipts"]) != 2 or data["measurement_gaps"]:
            raise RuntimeError("Collector lost the control exchange")
        COLLECTOR["package"](packets, support, destination)
    print("Captured one operator-controlled round trip:", run, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument(
        "--worker", help="Worker name from task.toml (default: first worker)"
    )
    args = parser.parse_args()
    if args.archive.exists():
        parser.error("Choose a new archive path")
    with REHEARSE["opened"](args.prefix, args.platform) as (lane, _, _, repo):
        capture(lane, repo, args.archive, args.worker)
