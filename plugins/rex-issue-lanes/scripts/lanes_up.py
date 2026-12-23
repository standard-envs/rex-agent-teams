#!/usr/bin/env python3
"""Start the issue lanes on this Mac: one Rex session, `<prefix>lanes`, with a window per seat.
Rex (superlogical.com/rex) keeps the session on its server, so it keeps running when the app
closes or restarts. Run it from any terminal on the Mac that runs the seats:

  python3 lanes_up.py [--lineup FILE] [--dir DIR] [--runs-root ROOT] [--run NAME]
                      [--workspace TITLE] [--fresh] [--roster] [--dry-run]

The session is labelled `lanes` (the lineup's `sessions` prefix goes before it, so "triage-" gives
`triage-lanes` and two teams on one Mac never share a session). Each seat (orchestrator, lane1,
..., watch, and board) is a window of it, labelled with the seat's name and holding one shell,
opened in the repo. The seat's launch line is typed into that shell, so the CLI runs in the shell
(up-arrow and Enter start it again after it exits):

  export TEAM_TRANSPORT=rex TEAM_SEAT=<seat> TEAM_RUN=<run folder>; <command>

TEAM_TRANSPORT=rex arms agent-team's inbox hooks, and a `claude` command gets `--plugin-dir
<agent-team folder>` right after the program, so those hooks load in every Claude seat, and
orchestra.claude_function comes before it, so a bare `claude --resume` typed there later loads them
too. Every other CLI gets the team's hooks from orchestra.py, as the Mac team's do. A seat whose
window is already open is left alone and nothing is typed into it; running this again
reopens only the windows that are missing. A window that holds no terminal (nothing runs in it) is
closed first, so the seat's label names one window. --fresh kills the lanes session, which ends
those seats, and starts the lineup in a new run folder (the old one is kept); it refuses when this
shell is itself one of the seats.

The record is the Postgres database the lineup's `store` names, as the Mac team's is (agent-team's
launch/mac --setup-db makes it); a lineup without one keeps its record in the run folder's files.
The run's roster has transport `rex`: the session's id, and for each seat the id of its
terminal block, so `team send` reaches a seat through its block (a Claude seat gets the message
through the inbox hooks; it is never typed). A rerun that finds a seat on a different block than
the roster recorded knows it was restarted. --roster starts, types and closes nothing: it writes
the roster for seats that were started by hand (each a window labelled with its seat, in the
lanes session), so the orchestrator knows its team. The board window runs `board.py show` every
15 s and also serves the live board, with its comment boxes, on this Mac's tailnet address
(127.0.0.1 without Tailscale), so http://<this Mac>:8899/ opens it from your other machines on the
tailnet; a file run's is http://<this Mac>:8899/board.html. The page is opened once in this Mac's
browser when it answers. --agent-team prints the agent-team
plugin folder these lanes run on, and exits.

To look at lanes running on another machine:

  python3 lanes_up.py --view-from mac1 [--lineup FILE]

The Rex app shows another host's sessions directly (add the host with `rex hosts`, then open its
`lanes` session), so there is nothing to attach. --view-from reads that host's Rex server
(`rex -S mac1`), lists which seats of the lineup run there and which don't (exit 1), and opens the
board page in this Mac's browser when mac1 serves it. It starts, types into and closes nothing.
Seats are started on their own machine, where they have its logins.

A lineup may set `sessions`, a prefix for its session label ("triage-" gives `triage-lanes`), and
`board_port`, the port its board is served on. A second team on the same Mac needs both, since the
board port is one per Mac.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LINEUP = HERE.parent / "lineups" / "lanes.json"


def agent_team() -> Path:
    """The agent-team plugin these lanes run on: $AGENT_TEAM_DIR when set, else the sibling
    plugin of a checkout (plugins/rex-agent-team beside plugins/rex-issue-lanes), else the newest
    rex-agent-team in the same plugin cache (<marketplace>/rex-agent-team/<version> beside
    <marketplace>/rex-issue-lanes/<version>)."""
    found = os.environ.get("AGENT_TEAM_DIR")
    if found:
        return Path(found).expanduser().resolve()
    plugin = HERE.parent
    if (plugin.parent / "rex-agent-team" / "scripts" / "orchestra.py").exists():
        return plugin.parent / "rex-agent-team"
    cached = [p.parents[1] for p in plugin.parent.parent.glob("rex-agent-team/*/scripts/orchestra.py")]
    if cached:
        return max(cached, key=lambda p: p.stat().st_mtime)
    sys.exit(
        "lanes_up.py: rex-agent-team not found; install the rex-agent-team plugin beside "
        "rex-issue-lanes, or set AGENT_TEAM_DIR to its folder"
    )


AGENT_TEAM = agent_team()
sys.path.insert(0, str(AGENT_TEAM / "scripts"))
import orchestra
import rexcli
import store
import team

RUNS = os.environ.get("TEAM_RUNS_ROOT") or "~/.local/state/rex-agent-team/lanes/runs"
TAILSCALE = ("tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
BOARD_PORT = 8899
SESSION = "lanes"  # the Rex session's label, after the lineup's `sessions` prefix
RECORDED = (
    "cli",
    "model",
    "reasoning",
    "model_window",
    "command",
)  # what a seat was started with
Error = orchestra.OrchestraError


def run_cmd(argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        raise Error(f"not found: {argv[0]}")


def host_tag() -> str:
    """Ends a new run's name, so two Macs filing runs into one synced folder never collide."""
    name = os.environ.get("LANES_HOST") or socket.gethostname().split(".")[0]
    return team.safe_name(name.lower()) or "mac"


class Lanes:
    """The seats' windows in the one Rex session `<prefix>lanes`, each labelled with its tab
    name (the prefix goes on the session, so two teams on one Mac never take each other's
    `orchestrator` or `board`). `server` is a Rex host (`rex -S`); None is this Mac's server."""

    def __init__(self, tabs: list[str], prefix: str = "", server: str | None = None):
        self.tabs, self.prefix, self.server = tabs, prefix, server
        self.session: str | None = None  # the session's id, once it exists
        self.blocks: dict[str, str] = {}  # tab -> the block id of its terminal
        self.empty: list[tuple[str, str]] = []  # (tab, window id) of seat windows with no terminal

    @property
    def label(self) -> str:
        return self.prefix + SESSION

    def sessions(self) -> set[str]:
        """The tabs whose window holds a terminal, read from Rex now; also notes the session's
        id and the seat windows that hold none."""
        self.session, self.blocks, self.empty = None, {}, []
        found = rexcli.find_session(self.label, self.server)
        if not found:
            return set()
        self.session = str(found["session_id"])
        for w in rexcli.inspect(self.session, self.server).get("windows") or []:
            tab = str(w.get("label") or "")
            if tab not in self.tabs:
                continue
            terminals = rexcli.terminal_blocks(w)
            if terminals and tab not in self.blocks:
                self.blocks[tab] = str(terminals[0]["block_id"])
            elif not terminals:
                self.empty.append((tab, str(w.get("window_id") or "")))
        return set(self.blocks)

    def prune_empty(self) -> None:
        """Close the seat windows that hold no terminal. Nothing runs in them, and a second
        window with the seat's label would make its name ambiguous. A window that holds a
        terminal is never touched."""
        if not self.empty or not self.session:
            return
        names = sorted({tab for tab, _ in self.empty})
        for _, window in self.empty:
            rexcli.close_window(self.session, window, self.server)
        print(f"closed windows that run nothing: {', '.join(names)}", file=sys.stderr)
        self.sessions()  # closing a session's last window can end the session

    def start(self, tab: str, cwd: Path) -> None:
        """Open the seat's window, a fresh shell in `cwd`. The first one creates the session."""
        if self.session is None:
            self.session, _, block = rexcli.new_session(self.label, str(cwd), tab, self.server)
        else:
            _, block = rexcli.new_tab(self.session, tab, str(cwd), self.server)
        self.blocks[tab] = block

    def kill(self) -> None:
        """End the session, and with it every seat in it."""
        if self.session:
            rexcli.kill_session(self.session, self.server)
        self.session, self.blocks, self.empty = None, {}, []

    def type_line(self, tab: str, line: str) -> None:
        rexcli.type_line(self.blocks[tab], line, self.server)


def pick_run(
    root: Path, name: str | None, title: str, session: str | None, label: str, tag: str, opts: dict[str, Any]
) -> Path:
    """The named run, else the run that recorded the live session (Rex never reuses an id), else
    the newest run of these lanes: this title, in a session of this label. Else a new one. One on
    files is found too when the lineup has a `store`, for the launcher to refuse."""
    dsn, team_name = opts["store"], opts["team"]
    # under `root` only, as a file run is: the database's runs of this team may be anywhere
    owners = [r for r in orchestra.session_runs(root, session, dsn, team_name) if r.parent == root] if session else []
    if name:
        run = root / team.safe_name(name)
        if owners and run.resolve() not in [o.resolve() for o in owners]:
            raise Error(
                f"session {label!r} is open for run {owners[0].name}, and its seats stay on it: leave"
                " --run off, or add --fresh to end them"
            )
        return run
    if owners:
        return owners[0]
    found = store.run_for_lanes(dsn, team_name, title, label, root) if dsn else None
    return found or on_files(root, title, label) or new_name(root, tag, opts)


def on_files(root: Path, title: str, label: str) -> Path | None:
    """The newest run of these lanes, this title in a session of this label, that keeps its roster
    in a file."""
    for p in sorted(root.glob("*/agents.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if (data.get("lanes_workspace"), data.get("lanes_session")) == (title, label):
            return p.parent
    return None


def new_name(root: Path, tag: str, opts: dict[str, Any]) -> Path:
    taken = store.run_ids(opts["store"]) if opts["store"] else frozenset()
    return orchestra.pick_run(root, None, None, tag, taken=taken)


def prepare_run(run: Path, raw: bytes, opts: dict[str, Any]) -> None:
    """The run's folder and what belongs in it; a new run of a lineup with a `store` is a Postgres
    run."""
    if (dsn := opts["store"]) and not run.exists():
        lock = orchestra.teamrun.STATE / opts["team"] / "board.lock"
        store.new_run(run, dsn, opts["team"], run.name, lock, {"transport": "rex", "run": run.name})
    orchestra.prepare_run(run, raw, opts["templates"], opts["paths"])


def as_started(raw: bytes, started: dict[str, dict[str, Any]]) -> bytes:
    """The lineup `raw` with what each seat in `started` was started with in place of its own
    settings: the board reads a seat's rung from the run's lineup.json."""
    if not started:
        return raw
    data = json.loads(raw)
    agents = data["agents"] if isinstance(data, dict) else data
    pairs = agents.items() if isinstance(agents, dict) else ((None, r) for r in agents)
    for key, r in pairs:
        r.update(started.get(str(r.get("tab_title") or key or ""), {}))
    return (json.dumps(data, indent=2) + "\n").encode()


def tailnet() -> tuple[str, ...] | None:
    """This Mac's tailnet IPv4, the name other Macs reach it by and its `tailscale`, or None
    without Tailscale."""
    found = os.environ.get("LANES_TAILSCALE")
    for cand in [found] if found else TAILSCALE:
        exe = shutil.which(cand) or (cand if Path(cand).exists() else None)
        if not exe:
            continue
        r = subprocess.run(
            [exe, "status", "--json"], capture_output=True, text=True, check=False
        )
        try:
            me = json.loads(r.stdout)["Self"]
        except (ValueError, KeyError, TypeError):
            continue
        ips = [ip for ip in me.get("TailscaleIPs") or [] if "." in ip]
        if ips:
            return ips[0], (me.get("DNSName") or "").rstrip(".") or ips[0], exe
    return None


PORT = {"lineup": 0}  # a lineup's own `board_port`, set once it is read


def board_port() -> int:
    return int(os.environ.get("LANES_BOARD_PORT") or PORT["lineup"] or BOARD_PORT)


def team_settings(lineup: Path, raw: bytes) -> str:
    """The lineup's `sessions` prefix ("" without one); also notes its `board_port`."""
    data = json.loads(raw)
    data = data if isinstance(data, dict) else {}
    prefix, port = data.get("sessions", ""), data.get("board_port", 0)
    if not isinstance(prefix, str) or (
        prefix and not re.fullmatch(r"[A-Za-z][\w-]*", prefix)
    ):
        raise Error(f'{lineup}: `sessions` must be a name such as "triage-"')
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port < 65536:
        raise Error(f"{lineup}: `board_port` must be a port number")
    PORT["lineup"] = port
    return prefix


def board_line(run: Path, web: tuple[str, ...] | None, live: bool) -> str:
    """The board window's line: serve the board on the tailnet address only (so your other
    machines on the tailnet can open it; it ends with the session), then `board.py show` every
    15 s. A Postgres run's is the live board (`live`), served to this Mac alone without a tailnet;
    a file run's is its folder."""
    show = orchestra.remote_board_line(run, [sys.executable])
    port = str(board_port())
    if live:
        # it asks tailscale who posts a comment, and the app's is on nobody's PATH
        asks = ["env", f"BOARD_TAILSCALE={shlex.quote(web[2])}"] if web else []
        server = [sys.executable, str(AGENT_TEAM / "scripts" / "board_server.py"), "--run", str(run)]
        serve = [*asks, *server, "--bind", web[0] if web else "127.0.0.1", "--port", port]
    elif web:
        serve = [sys.executable, "-m", "http.server", port, "--bind", web[0], "--directory", str(run)]
    else:
        return show
    return f"{shlex.join(serve)} >/dev/null 2>&1 & {show}"


def board_page(web: tuple[str, ...] | None, live: bool) -> str | None:
    if live:
        return f"http://{web[1] if web else '127.0.0.1'}:{board_port()}/"
    return f"http://{web[1]}:{board_port()}/board.html" if web else None


def page_answers(page: str) -> bool:
    try:
        with urllib.request.urlopen(page, timeout=3) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def open_board(page: str) -> bool:
    """Open the board page once in this Mac's browser, as soon as it answers (the server was
    started a moment ago): up to $LANES_BOARD_WAIT seconds (default 5). False when the page does
    not answer in time or the Rex app refuses to open it (its Remote Control setting is off)."""
    deadline = time.monotonic() + float(os.environ.get("LANES_BOARD_WAIT") or 5)
    while not page_answers(page):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)
    return rexcli.open_url(page)


def roster(
    run: Path, lanes: Lanes, workdir: Path, title: str, seats: list[dict], have: set
) -> dict[str, Any]:
    return {
        "run": run.name,
        "transport": "rex",
        "session": lanes.session,
        **({"rex_server": lanes.server} if lanes.server else {}),
        "lanes_workspace": title,
        "lanes_session": lanes.label,
        "dir": str(workdir),
        "agents": {
            s["tab"]: {
                "tab_title": s["tab"],
                "role": s["role"],
                "block": lanes.blocks[s["tab"]],
                "cli": s["cli"],
                "model": s["model"],
                "reasoning": s["reasoning"],
                "model_window": s["model_window"],
                "command": s["command"],
            }
            for s in seats
            if s["tab"] in have
        },
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--lineup", default=str(LINEUP))
    p.add_argument(
        "--dir", default=os.getcwd(), help="the repo every seat starts in (default: here)"
    )
    p.add_argument("--runs-root", default=RUNS)
    p.add_argument("--run", help="the run folder's name (default: these lanes' run)")
    p.add_argument(
        "--workspace",
        help="the title the roster records for these lanes (default: the lineup's); "
        "the Rex session is always `<prefix>lanes`",
    )
    p.add_argument(
        "--fresh",
        action="store_true",
        help="kill the lanes session first and start the lineup in a new run folder",
    )
    p.add_argument(
        "--roster",
        action="store_true",
        help="start nothing: write the run's roster from the seats already running",
    )
    p.add_argument(
        "--agent-team",
        action="store_true",
        help="print the agent-team plugin folder these lanes run on, and exit",
    )
    p.add_argument(
        "--view-from",
        metavar="HOST",
        help="start nothing: list the seats running on HOST's Rex server (rex -S HOST) "
        "and open its board page",
    )
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    if a.agent_team:
        print(AGENT_TEAM)
        return 0
    try:
        return view_from(a) if a.view_from else up(a)
    except (Error, team.TeamError, rexcli.RexError, store.pg.PgError) as e:
        print(f"lanes_up: {e}", file=sys.stderr)
        return 2


def up(a: argparse.Namespace) -> int:
    lineup = Path(a.lineup).expanduser().resolve()
    raw, seats = orchestra.load_lineup(lineup)
    opts = orchestra.lineup_options(lineup, raw)
    title = a.workspace or opts["workspace"] or "Lanes"
    workdir = Path(a.dir).expanduser().resolve()
    if not workdir.is_dir():
        raise Error(f"--dir {workdir} is not a directory")
    missing = sorted({s["cli"] for s in seats if not shutil.which(s["cli"])})
    if missing:
        raise Error(f"not on PATH: {', '.join(missing)}")
    if a.roster and a.fresh:
        raise Error("--roster starts and closes nothing, so it can't be --fresh")
    tabs = [s["tab"] for s in seats] + [orchestra.BOARD_TAB]
    lanes = Lanes(tabs, team_settings(lineup, raw))
    root = Path(a.runs_root).expanduser().resolve()
    have = lanes.sessions()
    # the run first: --fresh ends no seat when the database doesn't answer or won't take the run
    if a.fresh and not a.run:
        run = new_name(root, host_tag(), opts)
    else:  # --fresh ends the session, so no seat in it holds the run named
        session = None if a.fresh else lanes.session
        run = pick_run(root, a.run, title, session, lanes.label, host_tag(), opts)
    live = bool(opts["store"])
    taken = store.run_ids(opts["store"]) if live else set()  # the database answers before a seat is closed
    if live and run.exists() and not store.store_for(run).pg:
        raise Error(
            f"{run.name} keeps its record in files; --fresh without --run starts one on Postgres"
        )
    if live and not run.exists() and run.name in taken:
        raise Error(f"run {run.name} is already in the database; pass another --run")
    if a.fresh:
        if not a.dry_run:
            if os.environ.get("REX_BLOCK") in lanes.blocks.values():
                raise Error(
                    f"--fresh would kill the {lanes.label!r} session this shell runs in; "
                    "run it from another terminal"
                )
            prepare_run(run, raw, opts)  # made, in the database too, before a seat is ended
            lanes.kill()  # killing the session ends its seats
        lanes.session = None  # in a dry run too: it would be gone
        have = set()
    web = tailnet()
    page = board_page(web, live)
    if (
        a.roster
    ):  # records what runs now: an older roster (other names, models) is replaced
        return write_hand_roster(
            a, run, raw, opts, lanes, workdir, title, seats, have, web
        )
    orchestra.refuse_changed_seats(orchestra.roster_agents(run), seats, have)
    trust = orchestra.trust_folders(workdir)
    lines = {
        s["tab"]: orchestra.launch_line(s, run, trust) for s in seats if s["tab"] not in have
    }
    if orchestra.BOARD_TAB not in have:
        lines[orchestra.BOARD_TAB] = board_line(run, web, live)
    # its roster would take their seats from the run they are on, which may be under another root;
    # a session two runs recorded has seats on one that the other's roster names too
    on = {r.resolve() for r in orchestra.session_runs(root, lanes.session, opts["store"], opts["team"])} if live and have else set()  # fmt: skip
    if live and have and (not run.exists() or (on and on != {run.resolve()})):
        raise Error(
            f"{len(have)} seats are running on another run: --fresh ends them and starts every seat"
            f" on {run.name}, or pass that run's --run and --runs-root"
        )

    if a.dry_run:
        print(run)
        print(f"session {lanes.label!r} (lanes {title!r}), every seat in {workdir}")
        if lanes.empty:
            names = sorted({tab for tab, _ in lanes.empty})
            print(f"  first closes windows that run nothing: {', '.join(names)}")
        for n, tab in enumerate(tabs):
            if tab in have:
                print(f"  {tab}: running")
            elif not have and n == 0:
                print(f"  {tab}: rex new {lanes.label} -c {workdir} --window {tab}")
            else:
                print(f"  {tab}: rex window new {tab} -s {lanes.label} -c {workdir}")
            if tab in lines:
                print(f"      then types: {lines[tab]}")
        return 0

    for note in orchestra.write_hook_files(workdir, [s["cli"] for s in seats]):
        print(note, file=sys.stderr)
    prepare_run(run, raw, opts)
    lanes.prune_empty()
    for tab in tabs:
        if tab not in lanes.blocks:
            print(f"starting {tab}", file=sys.stderr, flush=True)
            lanes.start(tab, workdir)
    now = lanes.sessions()
    typed = [tab for tab in lines if tab in now]
    if typed:
        time.sleep(float(os.environ.get("LANES_PAUSE") or 1.0))  # let new shells start
    for tab in typed:
        lanes.type_line(tab, lines[tab])
    kept = orchestra.write_roster(run, roster(run, lanes, workdir, title, seats, now))
    orchestra.refresh_board(run)
    orchestra.start_watch(run)
    print(run)
    print(
        f"session {lanes.label!r} ({title}): started {len(typed)}, "
        f"{len(now) - len(typed)} were running"
    )
    if kept:
        print(f"roster changed: the old one is kept as {kept}")
    if page:
        print(f"board page{' from any Mac on the tailnet' if web else ''}: {page}")
        if orchestra.BOARD_TAB in typed and open_board(page):
            print("opened it in this Mac's browser")
    print(
        team.table(
            ["window", "state"], [[t, "live" if t in now else "MISSING"] for t in tabs]
        )
    )
    gone = [t for t in tabs if t not in now]
    if gone:
        print(f"no window: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def ssh_hostname(ssh: list[str], host: str) -> str:
    """The name ssh resolves HOST to (its tailnet name), for the board page's URL."""
    r = run_cmd([*ssh, "-G", host])
    found = (ln.split() for ln in r.stdout.splitlines())
    return next((f[1] for f in found if len(f) == 2 and f[0] == "hostname"), host)


def view_from(a: argparse.Namespace) -> int:
    """--view-from HOST: which seats run on HOST's Rex server, and its board page. The Rex app
    shows HOST's session itself, so no seat is attached, started, typed into or closed."""
    if a.fresh or a.roster:
        raise Error("--view-from only looks, so it can't be --fresh or --roster")
    lineup = Path(a.lineup).expanduser().resolve()
    raw, seats = orchestra.load_lineup(lineup)
    host = a.view_from
    opts = orchestra.lineup_options(lineup, raw)
    tabs = [s["tab"] for s in seats] + [orchestra.BOARD_TAB]
    lanes = Lanes(tabs, team_settings(lineup, raw), server=host)
    have = lanes.sessions()
    if not have:
        raise Error(
            f"no seat of this lineup is running on {host} ({', '.join(tabs)}): "
            "start them there first"
        )
    print(f"session {lanes.label!r} on {host} ({lanes.session})")
    print(team.table(["window", "state"], [[t, "live" if t in have else "MISSING"] for t in tabs]))
    print(f"to see it in the Rex app: add {host} with `rex hosts`, then open {lanes.label!r}")
    ssh = shlex.split(os.environ.get("LANES_SSH") or "ssh")
    name = ssh_hostname(ssh, host)
    page = board_page((name, name), bool(opts["store"]))
    if page_answers(page):
        print(f"board page: {page}")
        if not a.dry_run and rexcli.open_url(page):
            print("opened it in this Mac's browser")
    else:
        print(f"{host} does not serve a board page at {page}")
    gone = [t for t in tabs if t not in have]
    if gone:
        print(f"not running on {host}: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def write_hand_roster(
    a: argparse.Namespace,
    run: Path,
    raw: bytes,
    opts: dict[str, Any],
    lanes: Lanes,
    workdir: Path,
    title: str,
    seats: list[dict],
    have: set[str],
    web: tuple[str, ...] | None,
) -> int:
    """--roster: the run's roster for seats started by hand. No seat is started, typed into or
    closed."""
    tabs = [s["tab"] for s in seats] + [orchestra.BOARD_TAB]
    if not have:
        raise Error(
            f"no seat of this lineup is running here; each seat is a window of the Rex session "
            f"{lanes.label!r} labelled after it ({', '.join(tabs)})"
        )
    if a.dry_run:
        print(run)
        print(f"roster would list: {' '.join(t for t in tabs if t in have)}")
        return 0
    before = orchestra.roster_agents(run)
    new = roster(run, lanes, workdir, title, seats, have)
    held, started = [], {}
    for tab, seat in new["agents"].items():
        # A seat this run already recorded on this very block keeps its recorded model: Rex never
        # reuses a block id, so the same block is the same seat, not restarted, and a lineup
        # changed since does not describe it.
        old = before.get(tab)
        if (
            isinstance(old, dict)
            and old.get("block")
            and old.get("block") == seat["block"]
            and old.get("command")
            and (old.get("command"), old.get("model"))
            != (seat["command"], seat["model"])
        ):
            held.append(f"{tab} ({old.get('model')}, the lineup has {seat['model']})")
            started[tab] = {k: old[k] for k in RECORDED if k in old}
            seat.update(started[tab])
    raw = as_started(raw, started)
    prepare_run(run, raw, opts)
    kept = orchestra.write_roster(run, new)
    orchestra.refresh_board(run)
    print(run)
    print(f"roster: {' '.join(t for t in tabs if t in have)}")
    if held:
        print(f"kept the model each was started with: {', '.join(held)}")
        print(
            "  a seat takes the lineup's model when it is restarted (--fresh restarts all)"
        )
    gone = [t for t in tabs if t not in have]
    if gone:
        print(f"not running, so not in the roster: {' '.join(gone)}")
    if kept:
        print(f"roster changed: the old one is kept as {kept}")
    live = bool(opts["store"])
    page = board_page(web, live)
    if page and page_answers(page):
        print(f"board page{' from any Mac on the tailnet' if web else ''}: {page}")
    elif page:
        print("the board page isn't served yet; in the board window, Ctrl-C, then run:")
        print(f"  {board_line(run, web, live)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
