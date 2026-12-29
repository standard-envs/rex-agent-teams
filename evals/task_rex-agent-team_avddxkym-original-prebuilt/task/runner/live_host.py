"""Mirror visible messages and container output into private per-trial logs outside grading."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import runpy
import signal
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
clean = runpy.run_path(str(HERE / "live_trace.py"))["clean"]
layouts = runpy.run_path(str(HERE / "seat_traces.py"))["LAYOUTS"]
lock = threading.Lock()


def write_event(live, at, seat, kind, body):
    """Append each event as one block, with the actor on its first line."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", seat):
        raise ValueError("Invalid log name")
    clock = (
        at[11:19]
        if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d.*", at)
        else "--:--:--"
    )
    output = (
        f"{clock}  {seat}  {clean(kind).replace(chr(10), ' ')}  {clean(body).strip()}"
    )
    data = (output.replace("\n", "\n    ") + "\n").encode(errors="replace")
    names = {seat, "combined"}
    if seat == "environment" and kind in {"services", "lane", "hub"}:
        names.add(kind)
    with lock:
        for name in names:
            fd = os.open(
                live / (name + ".log"),
                os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW,
                0o600,
            )
            with os.fdopen(fd, "ab") as out:
                out.write(data)


def consume(lines, live, source, seats):
    """Treat all lane output as untrusted, including agent names and file paths."""
    for raw in lines:
        if source == "traces":
            try:
                at, seat, kind, body = json.loads(raw)
                if not all(isinstance(x, str) for x in (at, seat, kind, body)) or (
                    seat not in seats and seat != "environment"
                ):
                    continue
            except (ValueError, TypeError, RecursionError):
                continue
        else:
            at, _, body = raw.decode(errors="replace").partition(" ")
            seat, kind = "environment", source
        write_event(live, at, seat, kind, body)


def follow(live, lane, hub, service, seats):
    """Follow Docker logs from startup and read CLI transcripts as the lane records them."""
    commands = {
        src: ["docker", "logs", "--follow", "--timestamps", container]
        for src, container in (("services", service), ("hub", hub), ("lane", lane))
    }
    if seats:
        commands["traces"] = [
            "docker",
            "exec",
            "-i",
            "-u",
            "agent",
            "-e",
            "PGHOST=/tmp",
            "-e",
            "PGPORT=5433",
            lane,
            "python3",
            "-I",
            "-u",
            "-c",
            (HERE / "live_trace.py").read_text(),
            json.dumps(layouts),
        ]
    # Docker streams are children of this host observer, never of the paid CLI sessions.
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    with ExitStack() as stack:
        threads = []
        for source, cmd in commands.items():
            traces = source == "traces"
            process = stack.enter_context(
                subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE if traces else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=None if traces else subprocess.STDOUT,
                )
            )
            if traces:
                # Docker exec keeps the remote Python process alive if only its
                # local client dies. Close stdin so even an idle reader exits.
                stack.callback(process.stdin.close)
            else:
                stack.callback(process.terminate)
            thread = threading.Thread(
                target=consume, args=(process.stdout, live, source, seats), daemon=True
            )
            thread.start()
            threads.append(thread)
        while any(thread.is_alive() for thread in threads) and not stopped.wait(1):
            pass


if __name__ == "__main__":
    os.umask(0o077)
    directory, lane, hub, service, seats = sys.argv[1:]
    follow(Path(directory), lane, hub, service, json.loads(seats))
