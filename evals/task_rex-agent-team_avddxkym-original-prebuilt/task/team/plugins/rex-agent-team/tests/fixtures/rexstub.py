"""Point $TEAM_REX at fake_rex.py for one test, and read back what the fake recorded.

install() sets $TEAM_REX to `<python> fake_rex.py`, so rexcli runs the fake exactly as it would
run the real binary. A launcher test makes dozens of Rex calls, and a Python start costs about
70 ms, so by default install() also has subprocess.run answer a call to the fake in this process:
the same script, the same argv, its stdout, stderr and exit code, without the process start.
Every other command (ssh, git, psql) still runs for real. in_process=False keeps the real
subprocess, for the test that proves the $TEAM_REX wiring itself.
"""

from __future__ import annotations

import contextlib
import io
import json
import runpy
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

FAKE = Path(__file__).resolve().with_name("fake_rex.py")


def _run_fake(argv: list[str]) -> subprocess.CompletedProcess[str]:
    out, err, code = io.StringIO(), io.StringIO(), 0
    saved = sys.argv
    sys.argv = [str(FAKE), *argv]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            runpy.run_path(str(FAKE), run_name="__main__")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        sys.argv = saved
    return subprocess.CompletedProcess([str(FAKE), *argv], code, out.getvalue(), err.getvalue())


def install(monkeypatch: Any, state: Path, *, in_process: bool = True) -> Path:
    """The fake as this test's rex, its state in `state` (made here). Returns `state`."""
    state.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("FAKE_REX_STATE", str(state))
    monkeypatch.setenv("TEAM_REX", f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE))}")
    monkeypatch.setenv("TEAM_PAUSE", "0")
    if in_process:
        real = subprocess.run
        head = [sys.executable, str(FAKE)]

        def run(args: Any, *a: Any, **kw: Any) -> Any:
            if isinstance(args, list) and args[:2] == head:
                return _run_fake([str(x) for x in args[2:]])
            return real(args, *a, **kw)

        monkeypatch.setattr(subprocess, "run", run)
    return state


def state(d: Path) -> dict[str, Any]:
    p = d / "state.json"
    return json.loads(p.read_text()) if p.exists() else {"next": 100, "sessions": []}


def save(d: Path, st: dict[str, Any]) -> None:
    (d / "state.json").write_text(json.dumps(st))


def calls(d: Path) -> list[list[str]]:
    p = d / "calls.jsonl"
    return [json.loads(ln) for ln in p.read_text().splitlines()] if p.exists() else []


def make_session(
    d: Path, label: str, windows: list[str], server: str = "", cwd: str = "/"
) -> dict[str, Any]:
    """A live session as if a person had opened it: one shell window per label."""
    st = state(d)

    def new_id(kind: str) -> str:
        st["next"] += 1
        return f"{kind}:0000-{st['next']}"

    s = {
        "session_id": new_id("session"),
        "label": label,
        "server": server,
        "cwd": cwd,
        "windows": [
            {
                "window_id": new_id("window"),
                "label": w,
                "blocks": [
                    {"block_id": new_id("block"), "cwd": cwd, "input": "", "lines": [], "command": []}
                ],
            }
            for w in windows
        ],
    }
    st["sessions"].append(s)
    save(d, st)
    return s
