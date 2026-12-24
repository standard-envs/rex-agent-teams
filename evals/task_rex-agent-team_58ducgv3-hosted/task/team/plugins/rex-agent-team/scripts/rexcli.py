"""rexcli: the few Rex CLI calls the team's launchers and board need, in one place.

Rex (superlogical.com/rex) is a terminal multiplexer: a server keeps sessions, a session has
windows (the app's tabs) and a window holds blocks (panes, here always terminals). Every object
has an id that is never reused (session:<uuid>, window:<uuid>, block:<uuid>) and a label that can
change. A team is one session and one window, both labelled with the lane it works on; its seats are
that window's panes, each block labelled with its seat's name (orchestrator, agent1, ...). Any other
window is one seat or the board, named by the window. The roster keeps the block id, which also names its session, so a call that takes
`-s` and `-b` can pass the block id for both.

The binary is $TEAM_REX (default `rex`). `server` is a Rex host (a `rex hosts` label or an address)
passed as `-S`; None is the local server. Every function raises RexError on a failed call.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any


ORCHESTRATOR = "orchestrator"
UNNAMED = "shell"  # the label Rex gives a pane nobody named
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "login"}


class RexError(Exception):
    pass


def base(server: str | None = None) -> list[str]:
    cmd = shlex.split(os.environ.get("TEAM_REX") or "rex")
    return cmd + (["-S", server] if server else [])


def run(*args: str, server: str | None = None, check: bool = True) -> str:
    """The command's stdout; RexError with its stderr when it fails and check is set."""
    try:
        r = subprocess.run(
            base(server) + list(args), check=False, capture_output=True, text=True
        )
    except FileNotFoundError:
        raise RexError(f"rex not found: {base(server)[0]}")
    if r.returncode != 0 and check:
        tail = (r.stderr or r.stdout or "").strip()[-300:]
        raise RexError(f"rex {' '.join(args[:2])} failed: {tail or f'exit {r.returncode}'}")
    return r.stdout


def run_json(*args: str, server: str | None = None) -> Any:
    """`--json` goes before a `--` (what follows `--` is a command to run, not rex's own flags)."""
    at = args.index("--") if "--" in args else len(args)
    out = run(*args[:at], "--json", *args[at:], server=server)
    try:
        return json.loads(out)
    except ValueError as e:
        raise RexError(f"rex {' '.join(args[:2])} --json is not JSON: {e}")


# ------------------------------------------------------------------------------------- reading


def sessions(server: str | None = None) -> list[dict[str, Any]]:
    """[{session_id, label}] for every session on the server."""
    data = run_json("ls", server=server)
    rows = data.get("sessions") if isinstance(data, dict) else data
    return [s for s in rows or [] if isinstance(s, dict)]


def find_session(label: str, server: str | None = None) -> dict[str, Any] | None:
    """The session labelled `label` (or with that id); RexError when two share the label."""
    hits = [s for s in sessions(server) if label in (s.get("label"), s.get("session_id"))]
    if len(hits) > 1:
        raise RexError(f"{len(hits)} Rex sessions are labelled {label!r}; rename or close one")
    return hits[0] if hits else None


def inspect(session: str, server: str | None = None) -> dict[str, Any]:
    return run_json("session", "inspect", session, server=server)


def terminal_blocks(window: dict[str, Any]) -> list[dict[str, Any]]:
    """The terminal blocks of a window from `session inspect`, in layer order."""
    out = []
    for layer in window.get("layers") or []:
        for b in layer.get("blocks") or []:
            if isinstance(b, dict) and str(b.get("creator_name") or "").endswith(".terminal"):
                out.append(b)
    return out


def is_team_window(window: dict[str, Any], session: dict[str, Any]) -> bool:
    """Whether the seats are this window's panes: it has the session's label, or, renamed since,
    the orchestrator's pane."""
    return window.get("label") == session.get("label") or any(
        b.get("label") == ORCHESTRATOR for b in terminal_blocks(window)
    )


def tabs(session: str, server: str | None = None) -> dict[str, dict[str, str]]:
    """{seat or tab name: {window_id, block_id}}: each named pane of the team's window by its own
    label, and any other window with a terminal by the window's, its first terminal block. The
    first one wins a name two share."""
    out: dict[str, dict[str, str]] = {}
    data = inspect(session, server)
    for w in data.get("windows") or []:
        blocks = terminal_blocks(w)
        if is_team_window(w, data):
            named = [(str(b.get("label") or UNNAMED), b) for b in blocks]
            named = [(name, b) for name, b in named if name != UNNAMED]
        else:
            named = [(str(w.get("label") or ""), b) for b in blocks[:1]]
        for name, b in named:
            if name:
                out.setdefault(
                    name, {"window_id": str(w.get("window_id")), "block_id": str(b["block_id"])}
                )
    return out


def team_panes(session: str, server: str | None = None) -> list[str]:
    """The block ids of the session's team window, in layer order; [] when it has none."""
    data = inspect(session, server)
    for w in data.get("windows") or []:
        if is_team_window(w, data):
            return [str(b["block_id"]) for b in terminal_blocks(w)]
    return []


def live_blocks(server: str | None = None) -> dict[str, tuple[str, str]]:
    """{block id: (session label, window label)} for every terminal block on the server."""
    out: dict[str, tuple[str, str]] = {}
    for s in sessions(server):
        sid = str(s.get("session_id") or "")
        try:
            data = inspect(sid, server)
        except RexError:
            continue  # closed between the listing and the read
        for w in data.get("windows") or []:
            for b in terminal_blocks(w):
                out[str(b["block_id"])] = (str(s.get("label") or ""), str(w.get("label") or ""))
    return out


def program_exited(info: dict[str, Any]) -> bool:
    """Whether the program of a block (the JSON of `rex block call process`) has exited: the
    foreground process is the block's own shell, back at its prompt. A tool a seat's CLI runs has
    the CLI among its ancestors, so it never counts."""
    fg = info.get("foreground")
    if not isinstance(fg, dict):
        return True
    child = info.get("child") or {}
    if child.get("pid") and fg.get("pid") == child.get("pid"):
        return True
    name = Path(str(fg.get("argv0") or fg.get("name") or "")).name.lstrip("-")
    parents = fg.get("ancestors") or info.get("ancestors") or []
    first = parents[0].get("pid") if parents and isinstance(parents[0], dict) else None
    return name in SHELLS and (not parents or first == child.get("pid"))


# ------------------------------------------------------------------------------------- changing


def new_session(
    label: str, cwd: str, window: str, server: str | None = None
) -> tuple[str, str, str]:
    """A session with one shell window labelled `window`; returns (session, window, block) ids."""
    data = run_json("new", label, "-c", cwd, "--window", window, server=server)
    first = (data.get("initial_windows") or [{}])[0]
    return str(data["session_id"]), str(first.get("window_id") or ""), str(first["block_ids"][0])


def new_tab(
    session: str,
    label: str,
    cwd: str,
    server: str | None = None,
    *,
    focus: bool = False,
    command: list[str] | None = None,
    keep_open: bool = False,
) -> tuple[str, str]:
    """A window labelled `label` in the session, running a shell (or `command`); returns its
    (window, block) ids. It does not take focus unless asked."""
    args = ["window", "new", label, "-s", session, "-c", cwd, f"--focus={str(focus).lower()}"]
    if keep_open:
        args.append("--keep-open")
    if command:
        args += ["--", *command]
    data = run_json(*args, server=server)
    return str(data.get("window_id") or ""), str(data["block_ids"][0])


def split(
    anchor: str, label: str, cwd: str, direction: str, share: float, server: str | None = None
) -> str:
    """A shell pane labelled `label` beside the block `anchor` (`direction` is right or below),
    with `share` of the space the two divide; returns its block id. It does not take focus."""
    data = run_json(
        "split", "-s", anchor, "-b", anchor, f"--split={direction}", "--ratio",
        str(round(share * 100)), "--label", label, "-c", cwd, "--focus=false", server=server,
    )  # fmt: skip
    return str(data["block_ids"][0])


def name_block(block: str, label: str, server: str | None = None) -> None:
    run("block", "rename", "-s", block, block, label, server=server)


def type_line(block: str, text: str, server: str | None = None, pause: float | None = None) -> None:
    """The text exactly as given into the block, a pause, then Enter as its own call."""
    run("send", "-s", block, "-b", block, "--", text, server=server)
    time.sleep(float(os.environ.get("TEAM_PAUSE") or 1.0) if pause is None else pause)
    run("send-key", "-s", block, "-b", block, "enter", server=server)


def rename_window(session: str, window: str, label: str, server: str | None = None) -> None:
    run("window", "rename", "-s", session, window, label, server=server)


def close_window(session: str, window: str, server: str | None = None) -> None:
    run("window", "close", "-s", session, window, server=server)


def kill_session(session: str, server: str | None = None) -> None:
    run("kill", session, server=server)


def open_url(url: str) -> bool:
    """Open a URL on the computer running the Rex app (`rex open`); False when the app refuses,
    as it does while its Remote Control setting is off."""
    try:
        run("open", url)
    except RexError:
        return False
    return True
