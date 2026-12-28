"""Read freshly appended native messages and board events inside the disposable lane."""

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import select


def clean(text):
    """Remove terminal controls and common credential forms before logging."""
    text = re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", " ", str(text))
    text = re.sub(r"(?i)(https?://)[^/@\s]+:[^/@\s]+@", r"\1[redacted]@", text)
    text = re.sub(r'(?i)\bbearer\s+[^\s"\x27,]+', "Bearer [redacted]", text)
    text = re.sub(
        r'(?i)(\b[\w-]*(?:token|password|api[_-]?key|secret|authorization)\b["\x27 ]*[:=]\s*["\x27 ]*)(?:Bearer\s+)?[^\s"\x27,]+',
        r"\1[redacted]",
        text,
    )
    return re.sub(
        r"\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[A-Za-z0-9_\-]+",
        "[redacted]",
        text,
    )


def appended(path, offsets):
    """Consume complete JSON lines. A CLI can flush half a record during a read."""
    with path.open("rb") as f:
        stat = os.fstat(f.fileno())
        inode, pos = offsets.get(path, (None, 0))
        if inode == stat.st_ino and pos <= stat.st_size:
            f.seek(pos)
        while raw := f.readline():
            if not raw.endswith(b"\n"):
                return
            offsets[path] = stat.st_ino, f.tell()
            try:
                row = json.loads(raw)
            except (ValueError, UnicodeError):
                continue
            if isinstance(row, dict):
                yield row


def show(value):
    if isinstance(value, list):
        return "\n".join(show(v) for v in value if isinstance(v, (dict, str)))
    if isinstance(value, dict):
        return (
            value.get("text")
            or value.get("command")
            or json.dumps(value, ensure_ascii=False)
        )
    return str(value or "")


def actions(row):
    """Emit visible words, tool actions and results without internal reasoning records."""
    kind = row.get("type")
    if kind == "response_item":
        row = row["payload"]
        kind = row.get("type")
    if kind in ("function_call", "custom_tool_call"):
        args = row.get("arguments", row.get("input", ""))
        try:
            args = json.loads(args)
        except (ValueError, TypeError):
            pass
        yield (
            row.get("name", "tool"),
            show(args.get("cmd", args) if isinstance(args, dict) else args),
        )
        return
    if kind in ("function_call_output", "custom_tool_call_output"):
        yield "result", show(row.get("output"))
        return
    if kind in (
        "GENERIC",
        "TOOL_CALL",
        "TOOL_RESULT",
        "COMMAND_STATUS",
        "RUN_COMMAND",
        "VIEW_FILE",
        "LIST_DIRECTORY",
    ) and row.get("content"):
        yield kind, show(row["content"])
        return
    msg = row.get("message", row)
    if not isinstance(msg, dict):
        return
    if msg.get("errorMessage"):
        yield "error", show(msg["errorMessage"])
    role = msg.get("role", kind)
    content = msg.get("content", [])
    if role == "tool" and isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "tool-result":
                yield "result", show(part.get("result"))
    elif role in ("toolResult", "tool", "tool_result", "TOOL_RESPONSE"):
        yield "result", show(content)
    elif role in ("assistant", "user", "PLANNER_RESPONSE", "USER_INPUT"):
        if isinstance(content, str):
            yield role, content
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                tag = part.get("type")
                if tag in ("text", "input_text", "output_text"):
                    yield role, show(part.get("text"))
                elif tag in ("tool_use", "toolCall", "tool-call"):
                    yield (
                        part.get("name", part.get("toolName", "tool")),
                        show(
                            part.get("input", part.get("arguments", part.get("args")))
                        ),
                    )
                elif tag in ("tool_result", "tool-result"):
                    yield "result", show(part.get("content", part.get("result")))
        for call in msg.get("tool_calls") or []:
            yield (
                call.get("name", "tool"),
                show(call.get("arguments", call.get("args"))),
            )


def grok(path, offsets):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("pragma trusted_schema=off")
        # Cursor updates records in place. A new value can keep the same
        # rowid and length, so compare content by session key.
        prior = offsets.get(path, {})
        current = {}
        for key, blob in db.execute(
            "select key,value from cursorDiskKV where key like 'agentKv:blob:%' order by rowid"
        ):
            if not isinstance(blob, (bytes, str)) or blob[:1] not in (b"{", "{"):
                continue
            current[key] = hashlib.sha256(
                blob.encode() if isinstance(blob, str) else blob
            ).digest()
            if prior.get(key) == current[key]:
                continue
            try:
                yield json.loads(blob)
            except ValueError:
                continue
        offsets[path] = current


def board(query):
    return subprocess.check_output(
        ["psql", "-XAt", "-v", "ON_ERROR_STOP=1", "rex_agent_team", "-c", query],
        text=True,
        stderr=subprocess.DEVNULL,
    ).splitlines()


def stream(layouts):
    home = Path.home()
    offsets = {}
    numbers = dict(events=0, messages=0)
    while not select.select([sys.stdin], [], [], 2)[0]:
        batch = []

        def emit(at, seat, kind, body):
            if not body:
                return
            now = datetime.now(timezone.utc).isoformat()
            stamp = (
                at
                if isinstance(at, str) and re.match(r"^\d{4}-\d\d-\d\dT", at)
                else now
            )
            batch.append((stamp, seat, str(kind), clean(body)))

        try:
            record = home / "runs/probe/lineup.json"
            if not record.is_file():
                continue
            lineup = json.loads(record.read_text())["lineup"]
            owners = {}
            for line in board(
                "select json_build_array(team,seat,session_id) from sessions where run_id='probe'"
            ):
                team, seat, sid = json.loads(line)
                if (
                    team == lineup
                    and re.fullmatch(r"[\w-]+", seat)
                    and re.fullmatch(r"[\w-]+", sid)
                ):
                    owners.setdefault(sid, set()).add(seat)
            for sid, seats in owners.items():
                if len(seats) != 1:
                    continue
                seat = next(iter(seats))
                for root, pattern, _ in layouts.values():
                    for path in (home / root).glob(pattern.format(sid=sid)):
                        if not path.is_file() or path.resolve() != path:
                            continue
                        rows = (
                            grok(path, offsets)
                            if path.suffix == ".sqlite"
                            else appended(path, offsets)
                        )
                        for row in rows:
                            try:
                                for kind, body in actions(row):
                                    emit(
                                        row.get("timestamp", row.get("created_at")),
                                        seat,
                                        kind,
                                        body,
                                    )
                            except (ValueError, AttributeError, TypeError, KeyError):
                                continue
            for table, n in numbers.items():
                for line in board(
                    f"select json_build_array(n,team,body) from {table} where run_id='probe' and n>{n} order by n"
                ):
                    number, team, row = json.loads(line)
                    numbers[table] = number
                    if team == lineup:
                        emit(
                            row.get("utc", row.get("ts")),
                            "environment",
                            table,
                            json.dumps(row, ensure_ascii=False),
                        )
        except (
            OSError,
            subprocess.CalledProcessError,
            sqlite3.Error,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as error:
            print(type(error).__name__, file=sys.stderr, flush=True)
        for event in sorted(batch, key=lambda item: item[0]):
            print(json.dumps(event), flush=True)


if __name__ == "__main__":
    stream(json.loads(sys.argv[1]))
