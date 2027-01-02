#!/usr/bin/env python3
"""orchestra: start a team of coding agents as the tabs of one Rex session on this Mac.

  orchestra.py up --lineup FILE --runs-root DIR [--dir WORKDIR] [--run NAME] [--workspace LABEL]
                  [--ssh HOST] [--no-board] [--dry-run]
  orchestra.py roster --run RUN_DIR

The Rex (superlogical.com/rex) port of the cmux launcher. Each agent is a tab of one Rex session:
a window labelled with the tab's name, holding one shell block. The launch line is typed into that
shell (rexcli.type_line), so a CLI that exits leaves its tab at a shell. Rex has no agent messages,
so a Claude seat gets its messages through the run's inbox, which this plugin's own hooks deliver
(inbox.py); every launch line exports TEAM_TRANSPORT=rex for them, and a Claude command gets
`--plugin-dir <this plugin>` right after its program word, so the hooks load even where the plugin
is not installed. Other CLIs get their messages typed (team.py), and the team's hooks from their
launch line (Codex, Antigravity, Pi: guarded) or a hook file in the start folder (Grok:
write_hook_files).

The lineup has the server's roster shape, {"agents": {TAB: {"cli", "model", "reasoning", "model_window",
"command"}}} (a list of objects with tab_title works too). As on the server, every command must start
with its tab's cli, and here the cli must also be on PATH. A command writes the model as {model}
and the effort as {reasoning} (an agy seat puts {reasoning} in its model name), filled from the
seat's own fields, so `model` and `reasoning` are what runs; one that spells them out is refused. The tab named
`orchestrator` is the orchestrator: every lineup has one, and it goes first.

up:
  - picks the run folder: --run NAME (refused while the session is open for another run, whose seats
    work and get their messages there); else the run under --runs-root whose agents.json names the
    live session (by its id, which Rex never reuses, else by its label, the newest); else the
    first free <yyyy-mm-dd-hhmmss>-<team>, then with -a, -b, ... under --runs-root, <team> being the
    lineup's `lineup` name (a lane's is the lane's own name), else its file's stem;
  - writes lineup.json (the lineup as launched; a different one is kept as lineup.<utc>.json), the
    team-run templates that are missing (an existing file is kept) and the board, so the board
    tab has a page to open. Each command is typed as the lineup writes it, so ~ and $VAR expand;
  - finds the session by label (--workspace, else the lineup's `workspace`, else `Mac Orchestra`).
    When it is missing, up creates it with the first tab, then adds one tab per lineup entry and
    a `board` tab. When it is there, up adds only the tabs it lacks, matched by window label, and
    never touches a tab that exists. A new tab does not take the focus;
  - starts each new tab in --dir (default: the current directory) by typing
    `export TEAM_TRANSPORT=rex TEAM_SEAT=<tab> TEAM_RUN=<run dir>; <command>` into its shell. The
    CLI runs in the tab's shell, not exec'd, so a CLI that exits leaves its tab and shell:
    up-arrow and Enter start it again. A Claude seat's line also defines a `claude` function before
    the command, so a bare `claude --resume <id>` typed there later loads the plugin too;
  - the board tab runs `board.py show` every 15 s (Rex has no browser block), and up asks the Rex
    app to open the board's page in this Mac's browser (`rex open`; the app refuses while its
    Remote Control is off, and up says so). Either way it prints the page's address;
  - when $TEAM_SLACK_TOKEN and $TEAM_SLACK_USER are set, a Postgres run also gets a `slack` tab: slack.py
    posts what the orchestrator is blocked on the person for, and brings the answers back (docs/slack.md);
  - reads the session back and writes RUN_DIR/agents.json, the roster team.py and board.py read:
    transport rex, the session's id and label, and per tab its block id, role, cli, model,
    reasoning and command. A different roster already there is kept first as agents.<utc>.json.
  It prints RUN_DIR first, then each tab with its model and block, and exits 1 when a tab is
  missing. --dry-run prints the run folder, the session and each tab's line, and changes nothing.

roster rewrites RUN_DIR/agents.json from the live session it names (by id, else by label), keeping
each tab's model and command from RUN_DIR/lineup.json: a tab closed and opened again by hand has a
new block.

Instead of `agents`, a lineup may name a `roster` file (relative to the lineup). Each machine has
its own (lineups/mac-roster.json, lineups/server-roster.json, issue-lanes' lanes-roster.json): an
`orchestrator` and a list of `seats`. The lineup's tabs are then `orchestrator` and <seat>1, <seat>2, ... (`seat` defaults to `agent`), one
per roster seat in order. `without` leaves seats out by model_window (a CLI this machine lacks), and
`extra` adds tabs, {tab: model_window}. The run folder's lineup.json is written with the agents
filled in.

A lineup may also set `workspace` (its session's label; --workspace wins), `ssh` (a Rex host; --ssh wins),
`templates` (a folder whose files replace the team-run templates of the same name, such as
brief.md) and `paths` ({name: path}, each filling {{name}} in the templates). The last two are
relative to the lineup file.

A lineup with a `store` (a Postgres DSN; lineups/mac.json names postgresql:///rex_agent_team, made by
launch/mac --setup-db) keeps the team's record in that database, as the server does (store.py): the
team is the lineup's `lineup` name, and the run folder is only scratch (store.json, lineup.json,
msgs/, the templates). A live session's run is the team's Postgres run that names its id, else
the one that names its label (the newest), else the file run whose agents.json names its id (it
stays on files, with a note); otherwise up makes a new Postgres run, its name also skipping every run id
already in the database. The board tab opens the live board, a board_server.py on `board_bind`:`board_port`
(default 127.0.0.1:8897) that up starts (or restarts for this run) before the tab opens; there
the person can comment on tickets. $ORCHESTRA_BOARD_SERVER=0 starts no server. With --ssh the store is
not used: the host keeps its run in files.

--ssh HOST (or the lineup's `ssh`) puts the seats on another machine that runs a Rex server
(`rex server install ssh://HOST` once): every Rex call goes to it (`rex -S HOST`), so the session,
its shells and the seats' CLIs all run on HOST, the session outlives any client, and the Rex app on
this Mac shows it like a local one. The orchestrator runs there too, since the seats' inboxes are
files in the run folder on HOST. Each tab starts in WORKDIR on HOST and gets the same launch line.
The run folder lives on HOST: up runs this same script there over ssh (`files` picks and fills the
run folder and writes the CLIs' hook files, `save-roster` writes agents.json), so HOST must keep the
plugins checkout at the same path as this Mac. HOST is both the ssh host and the Rex host, so name it
the same way for both. The
roster gets `rex_server: HOST`, and the board tab runs `board.py show` on HOST every 15 s; no page
opens on this Mac, since the board's files are on HOST. A CLI missing from HOST's login PATH is a
warning, since the tabs' interactive shells also read .zshrc. $ORCHESTRA_SSH (default `ssh -o
BatchMode=yes -o ConnectTimeout=10`), $ORCHESTRA_REMOTE_SHELL (default `zsh -lc`, so HOST's login
PATH applies) and $ORCHESTRA_REMOTE_PYTHON (default `python3`) are the commands used to reach it.

$TEAM_REX is the rex command (default `rex`; rexcli.py). $TEAM_PAUSE is the seconds between a
typed line and its Enter (default 1). $ORCHESTRA_SETTLE is the seconds to wait between reads of
the new tabs (default 2, three tries). Exit 0 ok, 1 a tab is missing, 2 bad input or a Rex failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import board_server
import pg
import rexcli
import store
import team
import teamrun

TAB = board.SEAT_NAME
BOARD_TAB = board.BOARD_TAB
SLACK_TAB = board.SLACK_TAB
RESULT = (
    "orchestra-result: "  # the line a remote step's JSON is on, past any shell banner
)
DEFAULT_SESSION = "Mac Orchestra"
PLUGIN_DIR = Path(__file__).resolve().parents[1]  # a Claude seat loads this plugin's hooks from it


class OrchestraError(Exception):
    """Bad input or a Rex failure: exit 2."""


ROSTER_KEYS = ("roster", "seat", "without", "extra")


def templated(where: Path, name: str, seat: Any) -> None:
    """A seat as written in a roster or lineup file must take its model and reasoning from its
    own fields: `{model}` in its command, `{reasoning}` in its command or its model. A command
    that spells them out instead would run what it says while the board records the fields."""
    if not isinstance(seat, dict):
        return
    command = str(seat.get("command") or "")
    model = str(seat.get("model") or "")
    missing = []
    if model and "{model}" not in command:
        missing.append("{model} in its command")
    if seat.get("reasoning") and "{reasoning}" not in command + model:
        missing.append("{reasoning} in its command or model")
    if missing:
        raise OrchestraError(
            f"{where}: {name} needs {' and '.join(missing)}, so its `model` and `reasoning`"
            " are what runs"
        )


def fill(seat: Any) -> Any:
    """The seat with `{reasoning}` filled into its model, then `{model}` and `{reasoning}` into
    its command. A seat with nothing to fill comes back unchanged."""
    if not isinstance(seat, dict):
        return seat
    reasoning = str(seat.get("reasoning") or "")
    out = dict(seat)
    if isinstance(seat.get("model"), str):
        out["model"] = seat["model"].replace("{reasoning}", reasoning)
    if isinstance(seat.get("command"), str):
        out["command"] = (
            seat["command"].replace("{model}", str(out.get("model") or ""))
            .replace("{reasoning}", reasoning)
        )
    return out


def from_roster(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    """A lineup that names a `roster` file, with its `agents` filled in from that file: the
    roster's orchestrator, then <seat>1, <seat>2, ... for each of its seats in order, leaving out
    the `without` ones, then each `extra` tab. Seats are named by their model_window."""
    if "agents" in data:
        raise OrchestraError(f"{path}: give `roster` or `agents`, not both")
    ref = data["roster"]
    if not isinstance(ref, str) or not ref.strip():
        raise OrchestraError(f"{path}: `roster` must be a path")
    source = (path.parent / ref).expanduser().resolve()
    try:
        roster = json.loads(source.read_bytes())
    except OSError as e:
        raise OrchestraError(f"cannot read the roster {source}: {e.strerror}")
    except ValueError as e:
        raise OrchestraError(f"the roster {source} is not JSON: {e}")
    lead = roster.get("orchestrator") if isinstance(roster, dict) else None
    pool = roster.get("seats") if isinstance(roster, dict) else None
    if not isinstance(lead, dict) or not isinstance(pool, list):
        raise OrchestraError(
            f"{source}: needs an `orchestrator` object and a `seats` list"
        )
    by_name: dict[str, dict[str, Any]] = {}
    for s in pool:
        name = s.get("model_window") if isinstance(s, dict) else None
        if not isinstance(name, str) or not name or name in by_name:
            raise OrchestraError(
                f"{source}: every seat needs its own model_window, got {name!r}"
            )
        templated(source, name, s)
        by_name[name] = s
    templated(source, "the orchestrator", lead)
    prefix = data.get("seat", "agent")
    without = data.get("without") or []
    extra = data.get("extra") or {}
    if not isinstance(prefix, str) or not isinstance(without, list):
        raise OrchestraError(f"{path}: `seat` is a name and `without` a list")
    if not isinstance(extra, dict):
        raise OrchestraError(f"{path}: `extra` must map tab names to seat names")
    unknown = sorted({str(n) for n in [*without, *extra.values()] if n not in by_name})
    if unknown:
        raise OrchestraError(
            f"{path}: not in the roster: {', '.join(unknown)} (it has {', '.join(by_name)})"
        )
    kept = [s for name, s in by_name.items() if name not in without]
    agents = {"orchestrator": lead}
    agents |= {f"{prefix}{i}": s for i, s in enumerate(kept, 1)}
    for tab, name in extra.items():
        if tab in agents:
            raise OrchestraError(f"{path}: extra tab {tab} is already a seat")
        agents[tab] = by_name[name]
    return {k: v for k, v in data.items() if k not in ROSTER_KEYS} | {"agents": agents}


def load_lineup(path: Path, *, written: bool = True) -> tuple[bytes, list[dict[str, Any]]]:
    """The lineup's bytes as launched and its seats, orchestrator first. `written` is a lineup
    or roster file someone edits, so each seat must use {model} and {reasoning}; a run folder's
    lineup.json (written=False) already holds the filled commands."""
    try:
        raw = path.read_bytes()
        data = json.loads(raw)
    except OSError as e:
        raise OrchestraError(f"cannot read the lineup {path}: {e.strerror}")
    except ValueError as e:
        raise OrchestraError(f"the lineup {path} is not JSON: {e}")
    rewrite = False
    if isinstance(data, dict) and "roster" in data:
        data = from_roster(path, data)
        # the run folder keeps the lineup as launched, so it must not point back at the roster
        rewrite = True
    elif written:
        own = data.get("agents") if isinstance(data, dict) else data
        own_pairs = own.items() if isinstance(own, dict) else enumerate(own or [])
        for key, r in own_pairs:
            name = str(r.get("tab_title") or key) if isinstance(r, dict) else str(key)
            templated(path, name, r)
    agents = data.get("agents") if isinstance(data, dict) else data
    if isinstance(agents, dict):
        filled: Any = {k: fill(r) for k, r in agents.items()}
    elif isinstance(agents, list):
        filled = [fill(r) for r in agents]
    else:
        filled = agents
    if filled != agents:
        data = data | {"agents": filled} if isinstance(data, dict) else filled
        rewrite = True
    if rewrite:
        # the run folder records the commands that ran, with every {model} and {reasoning} filled
        raw = (json.dumps(data, indent=2) + "\n").encode()
    raws = data.get("agents") if isinstance(data, dict) else data
    if isinstance(raws, dict):
        pairs = list(raws.items())
    elif isinstance(raws, list):
        pairs = [(None, r) for r in raws]
    else:
        raise OrchestraError(f"{path}: no `agents` object or list")
    seats, seen = [], set()
    for key, r in pairs:
        if not isinstance(r, dict):
            raise OrchestraError(f"{path}: agent {key!r} is not an object")
        tab = str(r.get("tab_title") or key or "")
        if not TAB.match(tab) or tab in (BOARD_TAB, SLACK_TAB, rexcli.UNNAMED):  # UNNAMED reads as no seat
            raise OrchestraError(f"{path}: {tab!r} cannot be a tab name")
        if tab in seen:
            raise OrchestraError(f"{path}: tab {tab} appears twice")
        seen.add(tab)
        cli = str(r.get("cli") or "")
        try:
            argv = shlex.split(str(r.get("command") or ""))
        except ValueError as e:
            raise OrchestraError(f"{tab}: its command does not parse: {e}")
        if not argv or not cli or Path(argv[0]).name != cli:
            raise OrchestraError(f"{tab}: its command must start with its cli {cli!r}")
        command = str(r["command"]).strip()
        if "\n" in command or "\r" in command:
            raise OrchestraError(f"{tab}: its command must be one line")
        # by name only: the board and the message tools know the orchestrator as that seat
        role = "orchestrator" if tab == "orchestrator" else "agent"
        seats.append(
            {
                "tab": tab,
                "role": role,
                "cli": cli,
                "model": r.get("model"),
                "reasoning": r.get("reasoning"),
                "model_window": r.get("model_window"),
                "command": command,  # typed as written, so ~ and $VAR still expand
            }
        )
    if "orchestrator" not in seen:
        raise OrchestraError(f"{path}: the lineup needs a tab named orchestrator")
    return raw, sorted(seats, key=lambda s: s["role"] != "orchestrator")


def lineup_options(path: Path, raw: bytes) -> dict[str, Any]:
    """The lineup's own settings beside its agents: workspace, ssh, templates, paths, the team
    (its `lineup` name, else the file's stem), and the Postgres `store` with its board server's
    `board_bind` and `board_port`."""
    data = json.loads(raw)
    data = data if isinstance(data, dict) else {}
    base = path.parent

    def text(key: str) -> str | None:
        v = data.get(key)
        if v is not None and (not isinstance(v, str) or not v.strip()):
            raise OrchestraError(f"{path}: `{key}` must be a non-empty string")
        return v.strip() if v else None

    templates = text("templates")
    paths = data.get("paths") or {}
    if not isinstance(paths, dict) or not all(
        isinstance(k, str) and re.fullmatch(r"\w+", k) and isinstance(v, str)
        for k, v in paths.items()
    ):
        raise OrchestraError(f"{path}: `paths` must map names to path strings")
    port = data.get("board_port", 8897)
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        raise OrchestraError(f"{path}: `board_port` must be a port number")
    return {
        "workspace": text("workspace"),
        "ssh": text("ssh"),
        "templates": (base / templates).resolve() if templates else None,
        "paths": {k: str((base / v).resolve()) for k, v in paths.items()},
        "team": team.safe_name(text("lineup") or path.stem),
        "store": text("store"),
        "board_bind": text("board_bind") or "127.0.0.1",
        "board_port": port,
    }


def find_session(label: str, server: str | None = None) -> dict[str, Any] | None:
    """The live Rex session with this label (or id): {session_id, label}, or None. Two sessions
    with the label is an error, as Rex cannot tell which one is the team's."""
    return rexcli.find_session(label, server)


def session_tabs(
    session: dict[str, Any] | None, server: str | None = None, before: dict[str, Any] | None = None
) -> dict[str, dict[str, str]]:
    """The session's tabs by label, {label: {window_id, block_id}}; {} with no session. A seat of
    `before` (the run's roster) whose pane was renamed by hand is there under its seat name too."""
    tabs = rexcli.tabs(str(session["session_id"]), server) if session else {}
    moved = board.renamed_tabs(before, {label: t["block_id"] for label, t in tabs.items()})
    return tabs | {seat: tabs[now] for seat, now in moved.items()}


def session_runs(root: Path, sid: str, dsn: str | None, team_name: str | None) -> list[Path]:
    """The runs that recorded this Rex session's id: files under `root`, and the store's."""
    out = []
    for p in root.glob("*/agents.json"):
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and store.names_session(data, sid):
            out.append(p.parent)
    found = store.run_for_session(dsn, team_name or "", sid, None) if dsn else None
    return [*out, *([found] if found else [])]


def pick_run(
    root: Path,
    name: str | None,
    session: dict[str, Any] | None,
    tag: str = "mac",
    *,
    dsn: str | None = None,
    team_name: str | None = None,
    taken: set[str] | frozenset[str] = frozenset(),
    server: str | None = None,
) -> Path:
    """`tag` ends a new run's name: the lineup's team here, the host's name for seats on another machine, so
    two machines filing runs into one synced folder never pick the same name. `session` is the
    live Rex session ({session_id, label}). With `dsn` (a store lineup) its run is the team's
    Postgres run that names it (store.run_for_session: by id, else by label), else a file run that
    names its id; an older file run is picked by label only on files, never over a Postgres run.
    By label it is only a run whose seats are on the same machine (`server`, None for this one): two
    machines may have a session of one label.
    A new name skips `taken` (the run ids already in the database) as well as the folders under
    `root`."""
    if name:
        run = root / team.safe_name(name)
        owners = session_runs(root, str(session.get("session_id") or ""), dsn, team_name) if session else []
        if owners and run.resolve() not in [o.resolve() for o in owners]:
            raise OrchestraError(
                f"session {session.get('label')!r} is open for run {owners[0].name}, and its seats stay on it: leave"
                f" --run off, or start {run.name} in a session of its own with --workspace"
            )
        return run
    if session:
        sid, label = str(session.get("session_id") or ""), session.get("label")
        if dsn:
            found = store.run_for_session(dsn, team_name or tag, sid, label)
            if found:
                return found
        # the run whose roster names this session's id (Rex never reuses one), else the newest
        # run with the live session's label (the session was closed and made again)
        rosters = sorted(
            root.glob("*/agents.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        same_label = []
        for p in rosters:
            try:
                data = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            if store.names_session(data, sid):
                return p.parent
            if label and data.get("workspace") == label and (data.get("rex_server") or None) == server:
                same_label.append(p.parent)
        if same_label and not dsn:
            return same_label[0]
    # to the second: a lane's start is a new machine, which cannot see that an earlier start took the name
    stem = datetime.now().strftime("%Y-%m-%d-%H%M%S") + "-" + team.safe_name(tag)
    return root / next(n for n in teamrun.names(stem, "a") if not (root / n).exists() and n not in taken)


def program_end(command: str) -> int:
    """Where the command's first shell word ends, quotes included."""
    first = shlex.split(command)[0]
    for i in range(1, len(command) + 1):
        if i < len(command) and not command[i].isspace():
            continue
        try:
            if shlex.split(command[:i]) == [first]:
                return i
        except ValueError:  # cut inside a quote
            continue
    return len(command)


HOOKS = PLUGIN_DIR / "hooks"


def program(seat: dict[str, Any]) -> str:
    return Path(shlex.split(str(seat["command"]))[0]).name


def trust_folders(workdir: Path) -> list[str]:
    """The folders a CLI asks about before it starts in `workdir`: itself and, in a worktree, the
    repository's main checkout (Codex trusts that one)."""
    r = subprocess.run(
        ["git", "-C", str(workdir), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    common = Path(r.stdout.strip()) if r.returncode == 0 else None
    main = [str(common.parent)] if common and common.name == ".git" else []
    return list(dict.fromkeys([str(workdir), *main]))


def trust_flags(name: str, trust: list[str]) -> list[str]:
    """What a CLI needs on its command line to start with no trust prompt in the `trust` folders
    (trust_folders, on the seats' machine), and a Claude seat the whole plugin (inbox and team
    hooks), then each plugin a lane's image put under TEAM_PLUGINS_ROOT. The other CLIs' hooks are guarded()'s."""
    if name == "claude":
        root = os.environ.get("TEAM_PLUGINS_ROOT")
        extra = sorted(p for p in Path(root).iterdir() if (p / ".claude-plugin/plugin.json").is_file()) if root else []
        return ["--plugin-dir", str(PLUGIN_DIR), *(f for p in extra for f in ("--plugin-dir", str(p)))]
    if name == "codex":
        folders = ",".join(f'{json.dumps(d)}={{trust_level="trusted"}}' for d in trust)
        # bypass stops the hook-review prompt; -c trusts the folders, whose own hooks and MCP servers then
        # run (SECURITY.md). Both also keep a seat off Codex's shared process: removing them mixes seats.
        return ["--dangerously-bypass-hook-trust", "-c", f"projects={{{folders}}}"]
    if name == "agy":  # and the folder its hooks are in (guarded)
        return ["--settings", json.dumps({"trustedWorkspaces": [*trust, str(HOOKS / "antigravity")]})]
    if name == "pi":
        return ["--approve"]
    return []


def trusted(seat: dict[str, Any], trust: list[str]) -> str:
    """The seat's command as its tab runs it, before its hooks: its flags go right after the program
    word. The roster keeps the lineup's command, so a re-run compares like with like."""
    command, flags = str(seat["command"]), trust_flags(program(seat), trust)
    if not flags:
        return command
    cut = program_end(command)
    return f"{command[:cut]} {shlex.join(flags)}{command[cut:]}"


def hook_line(script: str) -> str:
    """The shell line a CLI's hook file runs for one of the team's hooks: nothing outside a team run."""
    return f'[ -z "$TEAM_RUN" ] || {shlex.quote(str(HOOKS / "run"))} {script}'


# CLI -> (the hook file it reads in its start folder, what the file holds). Grok takes hooks from
# files only; Claude Code's plugin hooks reach it only where its Claude Code settings let them, which a
# lane's do not.
GROK_HOOKS = (
    ".grok/hooks/agent-team.json",
    {
        "hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": hook_line("team_start.py"), "timeout": 30}]}],
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {"type": "command", "command": hook_line("team_guard.py"), "timeout": 30, "failClosed": True}
                    ],
                }
            ],
            "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": hook_line("team_after.py"), "timeout": 30}]}],
            "Stop": [{"hooks": [{"type": "command", "command": hook_line("team_stop.py"), "timeout": 30}]}],
            "StopFailure": [{"hooks": [{"type": "command", "command": hook_line("team_stop_failure.py"), "timeout": 5}]}],
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": hook_line("team_prompt.py"), "timeout": 30}]}],
        }
    },
)
HOOK_FILES = {"cursor-agent": GROK_HOOKS, "grok": GROK_HOOKS}
# this plugin's hooks folder, in any copy or version of it
HOOKS_IN = r".*/rex-agent-team(?:/[^/]+)?/hooks/"


def launcher_wrote(command: str) -> bool:
    """Whether a hook command is, word for word, one a launcher wrote: hook_line's, or the guard
    alone as the release before wrote it (`python3 <plugin>/hooks/team_guard.py`)."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if len(words) == 7 and words[:5] == ["[", "-z", "$TEAM_RUN", "]", "||"]:
        return bool(re.fullmatch(HOOKS_IN + "run", words[5]) and re.fullmatch(r"team_\w+\.py", words[6]))
    return len(words) == 2 and words[0] == "python3" and bool(re.fullmatch(HOOKS_IN + r"team_guard\.py", words[1]))


def team_wrote(text: str) -> bool:
    """Whether a hook file runs nothing but this plugin's team hooks: one a launcher wrote, this
    version or an earlier one."""
    try:
        data = json.loads(text)
        commands = [h["command"] for entries in data["hooks"].values() for e in entries for h in e["hooks"]]
    except (ValueError, TypeError, KeyError, AttributeError):  # not JSON, or not the shape a launcher writes
        return False
    return (
        set(data) == {"hooks"} and bool(commands)
        and all(isinstance(c, str) and launcher_wrote(c) for c in commands)
    )  # fmt: skip


def write_hook_files(workdir: Path, clis: Iterable[str]) -> list[str]:
    """Write the hook file of each of `clis` that reads one from its start folder, kept
    out of git by the repository's own info/exclude. One an earlier launcher wrote is written
    again; a file that is there with other contents is left alone. Returns a note for each one
    left alone."""
    notes = []
    for name in dict.fromkeys(clis):
        if name not in HOOK_FILES:
            continue
        rel, data = HOOK_FILES[name]
        path, text = workdir / rel, json.dumps(data, indent=2) + "\n"
        if path.exists():
            if path.read_text() == text:
                continue
            if not team_wrote(path.read_text()):
                notes.append(f"{path} is not this team's: the {name} seats run without the team's hooks")
                continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        r = subprocess.run(
            ["git", "-C", str(workdir), "rev-parse", "--path-format=absolute",
             "--git-path", "info/exclude", "--show-prefix"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        if r.returncode != 0:  # not a repository: nothing to keep it out of
            continue
        exclude, prefix = (r.stdout.split("\n") + [""])[:2]
        line = f"/{prefix}{rel}"
        old = Path(exclude).read_text() if Path(exclude).exists() else ""
        if line not in old.splitlines():
            Path(exclude).parent.mkdir(parents=True, exist_ok=True)
            Path(exclude).write_text(old + ("" if not old or old.endswith("\n") else "\n") + line + "\n")
    return notes


def named(command: str, run: str, tab: str) -> str:
    """A seat's command with its session named after the run: two runs use the same seat names, and
    a resume list shows both. Claude alone takes a name."""
    words = shlex.split(command)
    if not words or Path(words[0]).name != "claude" or {"-n", "--name"} & set(words):
        return command
    return f"{command} --name {shlex.quote(f'{run}-{tab}')}"


def guarded(command: str) -> str:
    """A seat's command with the plugin's hooks on it, for a CLI that loads no Claude Code plugin.
    Claude Code loads this one (trust_flags), and Grok (`cursor-agent`) its hook file (write_hook_files),
    so theirs is left alone."""
    words = shlex.split(command)
    cli = Path(words[0]).name if words else ""
    if cli == "codex":
        return f"{shlex.quote(str(HOOKS / 'codex'))} {command}"
    if cli == "pi":  # after the program word: Pi takes all that follows a `--` as the prompt
        cut = program_end(command)
        return f"{command[:cut]} -e {shlex.quote(str(HOOKS / 'pi.ts'))}{command[cut:]}"
    if cli == "agy":
        return f"{command} --add-dir {shlex.quote(str(HOOKS / 'antigravity'))}"
    return command


def seat_command(command: str, run: str, tab: str) -> str:
    """A seat's command as a team run starts it."""
    return guarded(named(command, run, tab))


def claude_function(flags: list[str]) -> str:
    """A shell function for a Claude seat's line, so that any `claude` typed in its shell gets `flags`: the
    resume line Claude prints as it exits names no plugin, and a seat ran 21 hours without its hooks (2026-12-22).
    A line that has them, as the seat's own does, is left as it is. A person's alias of that name would come
    first, so it goes. In bash and zsh only, and in `eval`: Fish and dash cannot read it, and would drop the whole line."""
    body = (
        'unalias claude 2>/dev/null; function claude { case "$*" in *--plugin-dir*) command claude "$@";; '
        f'*) command claude {shlex.join(flags)} "$@";; esac; }}'
    )
    return f'[ -n "$BASH_VERSION$ZSH_VERSION" ] && eval {shlex.quote(body)}; '


def launch_line(seat: dict[str, Any], run: Path, trust: list[str]) -> str:
    """The line typed into a seat's shell: TEAM_TRANSPORT=rex arms the plugin's hooks, TEAM_SEAT and
    TEAM_RUN name the seat and run; a workflow lane also names its run, seat and lane for live tracing."""
    command = seat_command(trusted(seat, trust), run.name, seat["tab"])
    again = claude_function(trust_flags("claude", trust)) if program(seat) == "claude" else ""
    exports = (
        f"export TEAM_TRANSPORT=rex TEAM_SEAT={shlex.quote(seat['tab'])}"
        f" TEAM_RUN={shlex.quote(str(run))}"
    )
    if program(seat) in ("grok", "cursor-agent"):
        exports += " GROK_PROMPT_SUGGESTIONS=0"
    if lane := os.environ.get("SE_WORKFLOW_LANE"):
        exports += (
            f" SE_WORKFLOW_RUN={shlex.quote(run.name)}"
            f" SE_WORKFLOW_SEAT={shlex.quote(seat['tab'])}"
            f" SE_WORKFLOW_LANE={shlex.quote(lane)}"
        )
    return f"{exports}; {again}{command}"


def prepare_run(
    run: Path,
    raw_lineup: bytes,
    templates: Path | None = None,
    paths: dict[str, str] | None = None,
) -> None:
    """lineup.json, the templates that are missing, and the board. A Postgres run keeps its
    logbook and ledger in the database and has no board files, so it gets neither."""
    run.mkdir(parents=True, exist_ok=True)
    on_pg = store.store_for(run).pg
    old = run / "lineup.json"
    if old.exists() and old.read_bytes() != raw_lineup:
        old.rename(
            run / f"lineup.{team.utc_stamp()}.json"
        )  # the lineup this run had before
    old.write_bytes(raw_lineup)
    team.write_templates(run, templates, paths)
    if not on_pg:
        refresh_board(run)


def refresh_board(run: Path) -> None:
    """Rebuild the board views, unless board.md is an older run's hand-written board."""
    md = run / "board.md"
    if md.exists() and not board.generated(md):
        return
    with board.locked(run):
        board.render(run, board.read_events(run)[0])


def start_watch(run: Path, repo: str | None = None) -> None:
    """Start the run's two watchers in the background: board.py's keeps agents.json and the board in
    step with the tabs that are open, and minder.py tells seats the mistakes the second AI called out.
    hooks/pr_queue.py watches the repo's PRs (start_minder). Each exits by itself when one is already
    on this run, or when another run has taken its workspace. $ORCHESTRA_WATCH=0 starts none."""
    in_background(run, "watch", "board.py", "--run", str(run), "watch")
    start_minder(run, repo)


def start_minder(run: Path, repo: str | None = None) -> None:
    """The minder, and the PR queue's watcher with its ping to the orchestrator (of `repo`, else
    TEAM_REPO, else the run's repo)."""
    in_background(run, "minder", "minder.py", "--run", str(run))
    in_background(run, "pr_queue", "../hooks/pr_queue.py", "--run", str(run), *(["--repo", repo] if repo else []))


def in_background(run: Path, name: str, script: str, *args: str) -> None:
    """Run one of this folder's scripts on its own, as no seat and in no pane, with its output in the run's
    locks/: a helper started from a seat's pane that kept its REX_BLOCK was refused every send to that seat."""
    if os.environ.get("ORCHESTRA_WATCH") == "0":
        return
    (run / "locks").mkdir(parents=True, exist_ok=True)
    with (run / "locks" / f"{name}.log").open("a") as log:
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve().parent / script), *args],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            env={k: v for k, v in os.environ.items() if k not in ("TEAM_SEAT", "TEAM_RUN", "REX_BLOCK", "CMUX_TUI_TERMINAL_ID")},
            start_new_session=True,
        )


def roster_agents(run: Path) -> dict[str, Any]:
    """The tabs of the run's current roster (agents.json, or its seats in Postgres), or {}."""
    data = store.store_for(run).roster_data()
    before = data.get("agents") if isinstance(data, dict) else None
    return before if isinstance(before, dict) else {}


def refuse_changed_seats(
    before: dict[str, Any], seats: list[dict[str, Any]], have: dict[str, dict[str, Any]]
) -> None:
    """A tab left running keeps its model, so a lineup that changes it is refused: the roster
    and the report cards must name the model that actually runs. `before` is the run's roster."""
    def what(seat: dict[str, Any]) -> str:
        model, reasoning = seat.get("model"), seat.get("reasoning")
        return f"{model} ({reasoning})" if model and reasoning else (model or seat.get("command"))

    def differ(old: dict[str, Any], new: dict[str, Any]) -> str:
        was, ask = what(old), what(new)
        if was == ask:
            # same fields, another command: a tab whose command spelled out a different effort
            # than its `reasoning`, before the launcher filled {reasoning} in
            was, ask = old.get("command"), new.get("command")
        return f"{new['tab']} runs {was!r}, the lineup asks for {ask!r}"

    changed = [
        differ(before[s["tab"]], s)
        for s in seats
        if s["tab"] in have
        and isinstance(before.get(s["tab"]), dict)
        and (before[s["tab"]].get("command"), before[s["tab"]].get("model"))
        != (s["command"], s["model"])
    ]
    if changed:
        raise OrchestraError(
            "; ".join(changed) + ". Close those tabs (the person's call), then run up again"
        )


def build_roster(
    run: Path,
    session: dict[str, Any],
    tabs: dict[str, dict[str, str]],
    seats: list[dict[str, Any]],
    workdir: Path,
    server: str | None = None,
    before: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """agents.json: each seat's block id, which also names its session, and `rex_server` when the
    seats run on another host (team.py and board.py then call `rex -S` it). `workspace` is the
    session's label, how a later up finds the run after the session was made again. A seat of `before`
    (the run's roster until now) that the lineup no longer names stays while its pane is open: it
    still runs what its entry says."""
    agents = {}
    for s in seats:
        tab = tabs.get(s["tab"])
        if tab:
            agents[s["tab"]] = {
                "tab_title": s["tab"],
                "role": s["role"],
                "block": tab["block_id"],
                "cli": s["cli"],
                "model": s["model"],
                "reasoning": s["reasoning"],
                "model_window": s["model_window"],
                "command": s["command"],
            }
    for name, old in (before or {}).items():
        if name not in agents and name in tabs and isinstance(old, dict):
            agents[name] = {**old, "block": tabs[name]["block_id"]}
    return {
        "run": run.name,
        "transport": "rex",
        **({"rex_server": server} if server else {}),
        "session": session["session_id"],
        "workspace": session["label"],
        "dir": str(workdir),
        "board_block": (tabs.get(BOARD_TAB) or {}).get("block_id"),
        "agents": agents,
    }


def write_roster(run: Path, roster: dict[str, Any]) -> str | None:
    """Write agents.json; a different one already there is kept as agents.<utc>.json first. A
    Postgres run's roster goes to its runs and seats rows (they keep each seat's history), and
    nothing is kept aside: returns None."""
    st = store.store_for(run)
    if st.pg:
        st.write_roster(roster)
        return None
    dst = run / "agents.json"
    text = json.dumps(roster, indent=2) + "\n"
    kept = None
    if dst.exists() and dst.read_text() != text:
        backup = run / f"agents.{team.utc_stamp()}.json"
        n = 1
        while backup.exists():
            backup = run / f"agents.{team.utc_stamp()}-{n}.json"
            n += 1
        dst.rename(backup)
        kept = backup.name
    dst.write_text(text)
    return kept


class Remote:
    """The Mac the seats run on, over ssh. This same script runs there, from the same path, to
    read and write the run folder; the plugins checkout must sit at one path on both Macs."""

    MISSING = 97  # the remote shell's exit code when this script is not there

    def __init__(self, host: str):
        self.host = host
        self.ssh = shlex.split(
            os.environ.get("ORCHESTRA_SSH")
            or "ssh -o BatchMode=yes -o ConnectTimeout=10"
        )
        self.shell = os.environ.get("ORCHESTRA_REMOTE_SHELL") or "zsh -lc"
        self.python = shlex.split(
            os.environ.get("ORCHESTRA_REMOTE_PYTHON") or "python3"
        )
        self.script = Path(__file__).resolve()

    def result(self, *argv: str, stdin: str = "") -> dict[str, Any]:
        """The JSON the remote step printed on its RESULT line; a login shell's banner or other
        chatter on stdout is skipped."""
        out = self.orchestra(*argv, stdin=stdin)
        found = [ln[len(RESULT) :] for ln in out.splitlines() if ln.startswith(RESULT)]
        try:
            return json.loads(found[-1])
        except (IndexError, ValueError):
            raise OrchestraError(
                f"orchestra.py {argv[0]} on {self.host} printed no result: {out.strip()[-300:]}"
            )

    def orchestra(self, *argv: str, stdin: str = "") -> str:
        cmd = (
            f"test -f {shlex.quote(str(self.script))} || exit {self.MISSING}; "
            + shlex.join([*self.python, str(self.script), *argv])
        )
        try:
            r = subprocess.run(
                self.ssh + [self.host, f"{self.shell} {shlex.quote(cmd)}"],
                input=stdin,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError:
            raise OrchestraError(f"ssh not found: {self.ssh[0]}")
        if r.returncode == self.MISSING:
            raise OrchestraError(
                f"{self.host} has no {self.script}: keep the plugins checkout at the same path "
                f"there ({self.script.parents[3]})"
            )
        if r.returncode != 0:
            tail = (r.stderr or r.stdout).strip()[-300:]
            where = "ssh" if r.returncode == 255 else f"orchestra.py {argv[0]}"
            raise OrchestraError(f"{where} on {self.host} failed: {tail}")
        return r.stdout


def cmd_files(args: argparse.Namespace) -> int:
    """Run on the seats' host by `up --ssh`: pick the run folder and report it (and, with
    --write, fill it and write the CLIs' hook files in --dir). The lineup comes on stdin; prints one
    JSON object."""
    raw = sys.stdin.buffer.read()
    lineup_path = Path(args.lineup_path)
    opts = lineup_options(lineup_path, raw)
    root = Path(args.runs_root).expanduser().resolve()
    session = (
        {"session_id": args.session, "label": args.label} if args.session else None
    )
    run = pick_run(root, args.run, session, args.tag, server=args.tag)
    workdir, clis = Path(args.dir).expanduser(), [c for c in args.clis.split(",") if c]
    notes: list[str] = []
    if args.write:
        prepare_run(run, raw, opts["templates"], opts["paths"])
        notes = write_hook_files(workdir, clis)
    print(
        RESULT
        + json.dumps(
            {
                "run": str(run),
                "before": roster_agents(run),
                "missing": [c for c in clis if not shutil.which(c)],
                "dir_ok": workdir.is_dir(),
                "trust": trust_folders(workdir),
                "notes": notes,
            }
        )
    )
    return 0


def cmd_save_roster(args: argparse.Namespace) -> int:
    """Run on the seats' host by `up --ssh`: write agents.json from stdin, rebuild the board and start
    its watchers, the PR queue's included."""
    run = Path(args.run).expanduser().resolve()
    try:
        roster = json.loads(sys.stdin.read())
    except ValueError as e:
        raise OrchestraError(f"the roster on stdin is not JSON: {e}")
    kept = write_roster(run, roster)
    refresh_board(run)
    start_watch(run, args.repo)
    print(RESULT + json.dumps({"kept": kept}))
    return 0


def remote_board_line(run: Path, python: list[str]) -> str:
    """The board tab's line: `board.py show` every 15 s, run by `python` on the host the seats
    run on. Rex has no browser block, so the board tab is always this terminal."""
    show = shlex.join(
        [
            *python,
            str(Path(__file__).resolve().parent / "board.py"),
            "--run",
            str(run),
            "show",
        ]
    )
    return f"cd {shlex.quote(str(run))} && while :; do clear; {show}; sleep 15; done"


def up_remote(
    args: argparse.Namespace,
    raw: bytes,
    seats: list[dict[str, Any]],
    host: str,
    label: str,
    lineup_path: Path,
) -> int:
    """The seats, the session and the run folder on HOST: Rex calls go to HOST's Rex server,
    run-folder steps to this script on HOST over ssh."""
    if lineup_options(lineup_path, raw)["store"]:
        print(f"note: {host} keeps its run in files; the store is this Mac's database", file=sys.stderr)
    rem = Remote(host)
    # absolute but unresolved: the same path names the same folder on both machines, and this
    # Mac's symlinks say nothing about the host's
    workdir = Path(os.path.abspath(Path(args.dir or os.getcwd()).expanduser()))
    root = Path(os.path.abspath(Path(args.runs_root).expanduser()))
    session = find_session(label, host)
    ask = [
        "files",
        "--runs-root",
        str(root),
        "--dir",
        str(workdir),
        "--lineup-path",
        str(lineup_path),
        "--label",
        label,
        "--clis",
        ",".join(sorted({s["cli"] for s in seats})),
        "--tag",
        host,
        *(["--session", str(session["session_id"])] if session else []),
        *(["--run", args.run] if args.run else []),
    ]
    info = rem.result(*ask, stdin=raw.decode())
    if info["missing"]:
        # a login shell skips .zshrc, where the tabs' interactive shells may still find it
        print(
            f"warning: not on {host}'s login PATH: {', '.join(info['missing'])};"
            " a tab whose CLI is missing stops at its shell",
            file=sys.stderr,
        )
    if not info["dir_ok"]:
        raise OrchestraError(f"--dir {workdir} is not a directory on {host}")
    run, trust = Path(info["run"]), info["trust"]
    have = session_tabs(session, host, info["before"])
    refuse_changed_seats(info["before"], seats, have)
    new = [s for s in seats if s["tab"] not in have]
    want_board = not args.no_board and BOARD_TAB not in have

    board_line = remote_board_line(run, rem.python)

    if args.dry_run:
        print(run)
        how = f"add to {session['session_id']}" if session else "create"
        print(f"session: {label} ({how}) in {workdir} on {host}")
        for s in seats:
            print(
                f"  {s['tab']}: {'exists, left alone' if s['tab'] in have else launch_line(s, run, trust)}"
            )
        if want_board:
            print(f"  {BOARD_TAB}: {board_line}")
        return 0

    notes = rem.result(*ask, "--run", run.name, "--write", stdin=raw.decode())["notes"]
    wanted = [(s["tab"], launch_line(s, run, trust), workdir) for s in new]
    if want_board:
        wanted.append((BOARD_TAB, board_line, run))
    made = session is None
    repo = ["--repo", os.environ["TEAM_REPO"]] if os.environ.get("TEAM_REPO") else []

    def record(s: dict[str, Any]) -> None:
        # on record before the lines are typed, so no other run's watcher on the host takes it
        if made:
            early = build_roster(run, s, session_tabs(s, host), seats, workdir, host)
            rem.result("save-roster", "--run", str(run), *repo, stdin=json.dumps(early))

    session, note = open_tabs(label, session, wanted, host, opened=record)
    tabs = read_back(session, [s["tab"] for s in seats], host, info["before"])
    roster = build_roster(run, session, tabs, seats, workdir, host, info["before"])
    saved = rem.result("save-roster", "--run", str(run), *repo, stdin=json.dumps(roster))
    return report(
        run,
        f"{label} ({note}) on {host}",
        workdir,
        roster,
        seats,
        saved.get("kept"),
        f"board: tab {BOARD_TAB} on {host} ({roster['board_block'] or 'none'})",
        notes,
    )


GRID_ROWS = 5  # seats stacked in one column


def open_grid(
    first: str, rest: list[tuple[str, str, Path]], server: str | None = None
) -> list[str]:
    """The panes of `rest` beside the pane `first`, which keeps a full-height column on the left
    (the orchestrator's): equal columns of up to GRID_ROWS seats, each filled top to bottom.
    Returns their block ids in order."""
    columns = [rest[i : i + GRID_ROWS] for i in range(0, len(rest), GRID_ROWS)]
    heads, anchor = [], first
    for i, (name, _, cwd) in enumerate(c[0] for c in columns):
        left = len(columns) - i  # columns still to place, this one included
        anchor = rexcli.split(anchor, name, str(cwd), "right", left / (left + 1), server)
        heads.append(anchor)
    blocks = []
    for head, column in zip(heads, columns):
        blocks.append(head)
        for i, (name, _, cwd) in enumerate(column[1:], 1):
            left = len(column) - i
            blocks.append(
                rexcli.split(blocks[-1], name, str(cwd), "below", left / (left + 1), server)
            )
    return blocks


def open_tabs(
    label: str,
    session: dict[str, Any] | None,
    wanted: list[tuple[str, str, Path]],
    server: str | None = None,
    opened: Callable[[dict[str, Any]], Any] | None = None,
) -> tuple[dict[str, Any], str]:
    """Each wanted seat, (name, line, cwd) in order, as a pane of the session's one team window,
    which has the session's label, and a wanted board and Slack as tabs of their own, each with its line typed
    into its fresh shell (a shell, not the CLI exec'd: up-arrow and Enter restart a CLI that exits).
    With no session, the first one makes it. Every pane opens before any line is typed, and
    `opened` is called with the session in between. Returns the session and what was done."""
    own = (BOARD_TAB, SLACK_TAB)
    todo = [w for w in wanted if w[0] not in own]
    tabs = [w for w in wanted if w[0] in own]
    typed: list[tuple[str, str]] = []
    panes: list[str] = []
    if session is None:
        if not wanted:
            raise OrchestraError(f"session {label!r} is missing and there is no seat to open it with")
        first, line, cwd = (todo or tabs).pop(0)
        window = first if first in own else label
        sid, _, block = rexcli.new_session(label, str(cwd), window, server)
        session, note = {"session_id": sid, "label": label}, "created"
        typed.append((block, line))
        if first not in own:
            rexcli.name_block(block, first, server)
            typed += [(b, w[1]) for b, w in zip(open_grid(block, todo, server), todo)]
            todo = []
    else:
        sid = str(session["session_id"])
        note = f"existing {sid}, " + (f"added {len(wanted)}" if wanted else "nothing to add")
        panes = rexcli.team_panes(sid, server)
    if todo and not panes:  # a session whose team window was closed
        first, line, cwd = todo.pop(0)
        _, block = rexcli.new_tab(sid, label, str(cwd), server)
        rexcli.name_block(block, first, server)
        typed.append((block, line))
        typed += [(b, w[1]) for b, w in zip(open_grid(block, todo, server), todo)]
        todo = []
    for name, line, cwd in todo:  # a seat whose pane was closed: under the last one
        panes.append(rexcli.split(panes[-1], name, str(cwd), "below", 0.5, server))
        typed.append((panes[-1], line))
    for name, line, cwd in tabs:
        _, block = rexcli.new_tab(sid, name, str(cwd), server)
        typed.append((block, line))
    if opened:
        opened(session)
    for block, line in typed:
        rexcli.type_line(block, line, server)
    return session, note


def report(
    run: Path,
    where: str,
    workdir: Path,
    roster: dict[str, Any],
    seats: list[dict[str, Any]],
    kept: str | None,
    board_line: str,
    notes: list[str] | None = None,
) -> int:
    print(run)
    print(f"session: {where} in {workdir}")
    for note in notes or []:
        print(note)
    if kept:
        print(f"roster changed: the old one is kept as {kept}")
    rows = [
        [
            s["tab"],
            str(s["model"] or "-"),
            (roster["agents"].get(s["tab"]) or {}).get("block", "MISSING"),
        ]
        for s in seats
    ]
    print(team.table(["tab", "model", "block"], rows))
    print(board_line)
    gone = [s["tab"] for s in seats if s["tab"] not in roster["agents"]]
    if gone:
        print(f"missing: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def read_back(
    session: dict[str, Any],
    want: list[str],
    server: str | None = None,
    before: dict[str, Any] | None = None,
) -> dict[str, dict[str, str]]:
    """The session's tabs once every wanted tab shows, or after the last of three tries."""
    settle = float(os.environ.get("ORCHESTRA_SETTLE") or 2)
    tabs = session_tabs(session, server, before)
    for _ in range(2):
        if all(t in tabs for t in want):
            break
        time.sleep(settle)
        tabs = session_tabs(session, server, before)
    return tabs


def cmd_up(args: argparse.Namespace) -> int:
    lineup_path = Path(args.lineup).expanduser().resolve()
    raw, seats = load_lineup(lineup_path)
    opts = lineup_options(lineup_path, raw)
    label = args.workspace or opts["workspace"] or DEFAULT_SESSION
    host = args.ssh or opts["ssh"]
    if host:
        return up_remote(args, raw, seats, host, label, lineup_path)
    missing_cli = sorted({s["cli"] for s in seats if not shutil.which(s["cli"])})
    if missing_cli:
        raise OrchestraError(f"not on PATH: {', '.join(missing_cli)}")
    workdir = Path(args.dir or os.getcwd()).expanduser().resolve()
    if not workdir.is_dir():
        raise OrchestraError(f"--dir {workdir} is not a directory")
    root = Path(args.runs_root).expanduser().resolve()
    session = find_session(label)
    dsn, team_name = opts["store"], opts["team"]
    taken = store.run_ids(dsn) if dsn else frozenset()
    run = pick_run(root, args.run, session, team_name, dsn=dsn, team_name=team_name, taken=taken)
    fresh = bool(dsn) and not run.exists()  # a new run of a store lineup: a Postgres run
    if fresh and run.name in taken:
        raise OrchestraError(f"run {run.name} is already in the database; pass another --run")
    on_pg = fresh or store.store_for(run).pg
    before = roster_agents(run)
    have = session_tabs(session, before=before)
    refuse_changed_seats(before, seats, have)
    new = [s for s in seats if s["tab"] not in have]
    # a Postgres run's board is a page its server serves; a tab shows it only for a run on files
    serve = on_pg and os.environ.get("ORCHESTRA_BOARD_SERVER") != "0"
    want_board = not args.no_board and BOARD_TAB not in have and not (serve and session)
    bind, port = opts["board_bind"], opts["board_port"]
    url = f"http://{bind}:{port}/" if on_pg else (run / "board.html").as_uri()
    if dsn and not on_pg:
        print(
            f"note: {run.name} keeps its record in files; a new {label} session starts on Postgres",
            file=sys.stderr,
        )
    running = [s["tab"] for s in seats if s["tab"] in have]
    if fresh and running:
        print(
            f"{len(running)} tabs of {label} were started for another run: they stay on it"
            " until they are closed and up runs again",
            file=sys.stderr,
        )
    board_line = remote_board_line(run, [sys.executable])
    # Slack takes answers as comments, which only a Postgres run keeps
    slack = on_pg and SLACK_TAB not in have and all(map(os.environ.get, ("TEAM_SLACK_TOKEN", "TEAM_SLACK_USER")))
    slack_line = shlex.join([sys.executable, str(Path(__file__).resolve().parent / "slack.py"), "--run", str(run)])
    trust = trust_folders(workdir)

    if args.dry_run:
        print(run)
        print(
            f"session: {label} ({'add to ' + session['session_id'] if session else 'create'}) in {workdir}"
        )
        if on_pg:
            print("record: " + ("new Postgres run" if fresh else "Postgres"))
        for s in seats:
            print(
                f"  {s['tab']}: {'exists, left alone' if s['tab'] in have else launch_line(s, run, trust)}"
            )
        if want_board:
            if not serve:
                print(f"  {BOARD_TAB}: {board_line}")
            print(f"  and {url} opens in the browser")
        if slack:
            print(f"  {SLACK_TAB}: {slack_line}")
        return 0

    notes = write_hook_files(workdir, [s["cli"] for s in seats])
    if serve:  # a held port stops up here, before the new run
        board_server.check_port(bind, port)
    if fresh:
        try:
            store.new_run(
                run, dsn, team_name, run.name, teamrun.STATE / team_name / "board.lock",
                {"transport": "rex", "run": run.name},
            )  # fmt: skip
        except pg.PgError:  # a team on another machine took the id since it was read here: take the next
            if args.run or run.name not in store.run_ids(dsn):
                raise
            return cmd_up(args)
    prepare_run(run, raw, opts["templates"], opts["paths"])
    if serve:
        url = board_server.ensure(run, bind, port)  # up before the page first loads
    wanted = [(s["tab"], launch_line(s, run, trust), workdir) for s in new]
    if want_board and not serve:
        wanted.append((BOARD_TAB, board_line, run))
    if slack:
        wanted.append((SLACK_TAB, slack_line, run))
    made = session is None

    def record(s: dict[str, Any]) -> None:
        # on record before the lines are typed, so no other run's watcher takes it by its label
        if made:
            write_roster(run, build_roster(run, s, session_tabs(s), seats, workdir))

    session, note = open_tabs(label, session, wanted, opened=record)
    if want_board and not rexcli.open_url(url):
        notes.append(f"the Rex app did not open {url} (is its Remote Control on?); open it yourself")
    tabs = read_back(session, [s["tab"] for s in seats], before=before)
    roster = build_roster(run, session, tabs, seats, workdir, before=before)
    kept = write_roster(run, roster)
    if marker := os.environ.get("LANE_USAGE_RUN"):
        # The lane sampler must address this roster even if the VM clock moved backwards.
        try:
            board.write_atomic(Path(marker), f"{run}\n")
        except OSError as e:
            notes.append(f"lane-usage cannot send alerts: {e}")
    if not on_pg:
        refresh_board(run)
    start_watch(run)
    return report(
        run,
        f"{label} ({note})",
        workdir,
        roster,
        seats,
        kept,
        f"board: {url}",
        notes,
    )


def cmd_roster(args: argparse.Namespace) -> int:
    run = Path(args.run).expanduser().resolve()
    st = store.store_for(run)
    where = f"{run} (Postgres)" if st.pg else str(run / "agents.json")
    old = st.roster_data()
    if not isinstance(old, dict):
        raise OrchestraError(f"cannot read the roster of {where}")
    _, seats = load_lineup(run / "lineup.json", written=False)
    server = str(old.get("rex_server") or "") or None
    label = str(old.get("workspace") or DEFAULT_SESSION)
    # the session the roster names (Rex never reuses an id), else the live one with its label
    session = (find_session(str(old["session"]), server) if old.get("session") else None) or (
        find_session(label, server)
    )
    if session is None:
        raise OrchestraError(f"session {label!r} is not open; start it with up")
    before = old.get("agents") if isinstance(old.get("agents"), dict) else {}
    tabs = session_tabs(session, server, before)
    workdir = Path(old.get("dir") or os.getcwd())
    roster = build_roster(run, session, tabs, seats, workdir, server, before)
    kept = write_roster(run, roster)
    print(
        f"{where}: {len(roster['agents'])} tabs in {session['session_id']}"
        f"{f' (old roster kept as {kept})' if kept else ''}"
    )
    gone = [s["tab"] for s in seats if s["tab"] not in roster["agents"]]
    if gone:
        print(f"missing: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="orchestra.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("up", help="start the lineup's tabs in a Rex session")
    up.add_argument("--lineup", required=True)
    up.add_argument("--runs-root", required=True)
    up.add_argument(
        "--dir", help="where the agents start (default: the current directory)"
    )
    up.add_argument("--run", help="run folder name (default: picked, see above)")
    up.add_argument(
        "--workspace",
        metavar="LABEL",
        help=f"the session's label (default: the lineup's `workspace`, else {DEFAULT_SESSION})",
    )
    up.add_argument(
        "--ssh", metavar="HOST", help="run the seats on HOST's Rex server (rex -S HOST)"
    )
    up.add_argument("--no-board", action="store_true")
    up.add_argument("--dry-run", action="store_true")
    ro = sub.add_parser("roster", help="rewrite agents.json from the live session")
    ro.add_argument("--run", required=True)
    fi = sub.add_parser("files", help="(run by up --ssh on the seats' host)")
    fi.add_argument("--runs-root", required=True)
    fi.add_argument("--dir", required=True)
    fi.add_argument("--lineup-path", required=True)
    fi.add_argument("--label", required=True)
    fi.add_argument("--session")
    fi.add_argument("--run")
    fi.add_argument("--clis", default="")
    fi.add_argument("--tag", default="mac")
    fi.add_argument("--write", action="store_true")
    sr = sub.add_parser("save-roster", help="(run by up --ssh on the seats' host)")
    sr.add_argument("--run", required=True)
    sr.add_argument("--repo", help="the repo whose PRs the run watches: TEAM_REPO on the Mac")
    args = p.parse_args(argv)
    commands = {
        "up": cmd_up,
        "roster": cmd_roster,
        "files": cmd_files,
        "save-roster": cmd_save_roster,
    }
    try:
        return commands[args.cmd](args)
    except (
        OrchestraError, team.TeamError, board.BoardError, pg.PgError, board_server.ServerError,
        rexcli.RexError,
    ) as e:  # fmt: skip
        print(f"orchestra: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
