"""Pack the seats' own session records. Runs in the lane, whose tar cannot read nested files under emulation."""

import io
import os
import sys
import tarfile
from pathlib import Path

ROOTS = (".claude/projects", ".codex/sessions", ".gemini/antigravity-cli", ".pi/agent/sessions",
         ".grok/agent-host/sessions", ".cursor/projects", ".lane-commits", "runs/probe")


def wanted(path):
    return (path.suffix == ".jsonl" or path.name.startswith("session.sqlite") or path.name in ("start.json", "end.json", "team.toml")
            or path.match("board*.json") or path.match("runs/probe/inbox/*/*.json"))


os.chdir(Path.home())
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as out:
    for path in sorted(path for root in ROOTS for path in Path(root).rglob("*")):
        try:
            if not wanted(path) or path.is_symlink() or not path.is_file():
                continue
            # A seat can still be writing or replacing its files when a stop rule ends the run.
            entry, data = tarfile.TarInfo(str(path)), path.read_bytes()
            entry.size, entry.mtime = len(data), int(path.stat().st_mtime)
        except FileNotFoundError:
            continue
        out.addfile(entry, io.BytesIO(data))
