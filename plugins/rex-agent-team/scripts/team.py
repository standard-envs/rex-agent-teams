#!/usr/bin/env python3
"""team: message, log and score a team of coding agents running in Rex blocks, tmux panes or cmux surfaces.

  team.py [--run RUN_DIR] roster [--json]
  team.py [--run RUN_DIR] status
  team.py [--run RUN_DIR] [--seat NAME] send TAB MESSAGE|- [--from NAME] [--when-idle|--held|--force] [--log EVENT [--pr N]]
  team.py [--run RUN_DIR] [--seat NAME] assign TAB TICKET [--outside-merged] [--from NAME]
  team.py [--run RUN_DIR] clear TAB [--force]
  team.py [--run RUN_DIR] peek TAB [-n N]
  team.py [--run RUN_DIR] inbox [TAB] [-n N]
  team.py [--run RUN_DIR] log SEAT EVENT DETAIL [--pr N]
  team.py [--run RUN_DIR] tally [--round N] [--json]
  team.py init RUN_DIR --roster PATH
  team.py team --roster PATH --runs-root DIR [--remote-host HOST]
  team.py discover --rex SESSION [--server HOST] --name NAME [--orchestrator BLOCK] [--out PATH]
  team.py discover --workspace REF|TITLE --name NAME [--orchestrator SURFACE] [--out PATH]

team ("meet your team") is the orchestrator's first step after a restart. --roster is required: the
owner names the roster, and nothing picks one on its own. If PATH exists on this box it is read;
otherwise, with --remote-host, it is fetched with `scp -q HOST:PATH tmpfile` (a leading `~/` is kept
for the remote side, and a leading local $HOME is turned back into `~/`). RUN_DIR is DIR/<the
roster's top-level `run`, sanitized like tab names> (exit 2 if `run` is missing). A missing RUN_DIR
is created as init does; an existing one keeps its board, logbook, ledger and team.toml, gets any
missing template file filled in, and only its agents.json is replaced when the roster differs (the
old one is kept as agents.<utc>.json). Both build the board's views (board.md, board.html) with
board.py when one is missing, except over an older run's hand-written board.md. It prints RUN_DIR first, then `roster: <where it came from>`,
then the roster and status, and exits 1 if any tab is missing. A failed fetch exits 2.

discover builds a cmux roster from `cmux tree --all --json`: in the named workspace, every terminal
surface whose title looks like a seat (letters then digits: opus1, sonnet2, haiku1, codex1, ...)
becomes an agent, plus the orchestrator (--orchestrator, else the caller's own surface, wherever it
is; exit 2 when there is neither). The harness comes from the title (opus/sonnet/haiku/claude: claude; codex/gpt:
codex; gemini/agy: agy; grok: grok; cursor: cursor-agent) and the model is the title's letters. It prints the roster JSON,
or writes it to --out. With --rex it reads `rex session inspect` instead: every window labelled
like a seat gives its first terminal block, and the orchestrator is --orchestrator, else the window
labelled `orchestrator`, else (on this machine) the caller's $REX_BLOCK.

RUN_DIR (default: env TEAM_RUN) holds agents.json, the team's roster. Two shapes are read: an
object with `agents` (an object keyed by tab, or a list), or a plain list of agents. The top-level
`transport` is `tmux` (default, with `tmux_socket`), `cmux` or `rex` (with `session`, and
`rex_server` when the session lives on another machine's Rex server). Each agent has `tab_title`, `role`
(orchestrator|agent), `model`, `command`, and `tmux_target` (tmux), `surface` (cmux, a ref such as
surface:12) or `block` (rex, a block id); the harness is the first word of `command` (claude, codex, agy, grok, cursor-agent).

tmux: messages go in with send-keys: the text literally, a pause, then Enter as a separate call
(codex swallows an Enter that follows the text at once). cmux, following its agent-messages doc
(github.com/manaflow-ai/cmux/blob/main/docs/agent-messages.md): a claude seat always gets a cmux
agent message (`cmux agent message SURFACE --from NAME --json -- TEXT`, the text a plain argument:
no stdin `-`), which its own hooks deliver, never by typing, so a draft in its prompt is safe. An
idle Claude wakes for it; a busy one takes it at its next step. After $TEAM_VERIFY_WAIT seconds
(default 3) send reads the message's state from `cmux agent inbox`: delivered or read is fine;
still queued at an idle seat exits 3 (its Claude is not running through cmux's wrapper, or a
permission or question prompt is open); failed exits 1 with the reason. A busy codex seat gets a
message too (it takes it when its turn stops); an idle codex, and any other harness, gets the line
typed (`cmux send --paste`, then `cmux send-key enter` as its own call, then its screen is read
again). clear always types its slash command, then reads the screen once. Codex's `/new` opens
"Where should the new conversation run?" and agy's `/clear` opens its command list; when that menu
ends the screen with the row Enter picks highlighted (codex `1. Use current Git worktree`, agy
`/clear` alone in the prompt and first), clear presses Enter once more (cmux: `send-key --force`,
which cmux needs into an open dialog) and reads again. Another row highlighted, the menu above other
output, or the menu still up after that Enter presses nothing more and exits 1 "did not finish". A
harness with no row in CLEAR_MENU is not read. cmux never sends or clears into the caller's own
surface. inbox lists a seat's agent messages and their states.

rex: Rex has no agent messages, so a claude seat's message is a file in RUN_DIR/inbox/<tab>/
(inbox.py), handed over by the plugin's hooks: an async Stop/SessionStart hook wakes an idle seat,
a PreToolUse/UserPromptSubmit hook gives a busy one its messages at its next step. send waits
$TEAM_VERIFY_WAIT and reads the state as with cmux; queued is fine at a busy seat, and an idle one that
runs without the hooks (no inbox waiter) gets the line typed, with how to restart it. Busy, idle and
blocked for a claude seat come from the program status Claude reports to Rex, other seats from
their screen (`rex capture`). A busy codex, agy, grok, cursor-agent or pi seat gets an inbox file too,
its secrets hidden, which its team_after.py hook hands over with its next tool result and its
team_stop.py hook before its turn ends; send reports it delivered, or queued for its next tool call,
or types it after all when the seat went idle before a hook took it.
An idle or blocked one gets the line typed (`rex send`, then `rex send-key enter`), since typing is
what wakes it. Over rex and cmux, when an idle seat still shows the typed line in its box after the
wait, send presses Enter once more and reads it again. Nothing is sent or cleared into the caller's own block ($REX_BLOCK). A message with a newline,
or over 600 characters, is written to RUN_DIR/msgs/<utc>-<tab>.md and one pointer line is sent
instead, because a newline would submit early. A claude seat's inbox takes such a message whole, with
the file named after it, up to 4,000 characters (INLINE); what is typed is always the pointer. Every
send is appended to RUN_DIR/messages.jsonl.

--from launcher is lane-start sending the prompt the user launched the lane with. It waits up to 60 s
(READY_WAIT) for the lead's input box, since the CLI is still starting, and is held if none shows. Over rex a
prompt that starts with `/` is typed as written, with no `[from ...]`, so the lead's CLI runs the command; a
long one becomes the command and a pointer to its file.

--seat NAME, before or after the verb, names the sender for send and assign as --from does (--from
wins); the other verbs take it and it changes nothing there.

assign gives a seat a ticket: it makes `board.py take`'s checks, prints the ticket's class and rung
beside the seat's rung, clears the seat, and sends one message naming who is asking, the brief, the
ticket and its skills (skills/roles.toml). The seat takes the ticket itself. A refused check or a
busy seat sends nothing.

send --log EVENT also writes the message's logbook row, under the sender's name; a message that is
not sent is not logged, and a row that could not be written stops the send. A label that is too long or
holds other signs is fitted, for log too, and send prints the one it logged (`fit_label`).

log appends one row to RUN_DIR/logbook.md, `| mm-dd HH:MM | SEAT · PR N | EVENT | DETAIL |`, under
a lock, so ten seats never write over each other and nobody opens the file in an editor.

A pane is busy when one of its last 8 non-blank lines has the harness's working shape: claude
`esc to interrupt`; codex ` · Working · `, a bullet/spinner status line with
`(... • esc to interrupt)`, alone or before a ` · ...` status such as a running background terminal,
or the streaming footer `← for agents · esc to interrupt` (with or
without right-aligned badges such as warnings; idle shows ` · Ready · ` or
`← for agents · ? for shortcuts`); agy a braille spinner then
text, or the line `esc to cancel`; grok a braille spinner line; cursor-agent a spinner then a word (`⠘⠣ Running`). Plain
text such as "Working tree clean" is not busy. A message holding a control character (C0 except tab
and newline, DEL, C1, U+2028/9) is refused with exit 2, sender included. clear refuses a busy pane
unless --force (cmux can take Antigravity's empty prompt for an open dialog, so a line goes there
with cmux's own --force). send does not refuse a busy pane, since agy, Grok, Cursor and Codex queue
what comes in during a turn (seen live over tmux in agent-team): a claude pane gets its message
(tmux: the typed line; cmux: a cmux message; rex: an inbox file), a codex pane over cmux without a
relay gets a cmux message, and any of the others gets the line typed, which its CLI queues for after
its current step (over rex they get an inbox file, as above). The output then says "queued", and a
queued message is not a problem (exit 0).
cmux takes a busy Antigravity prompt for an open dialog, so the line goes there with cmux's own
--force. pi is the exception outside rex: its mid-turn queueing has not been shown, so a busy pi pane
is treated as before, refused unless --force, until it is shown to queue. Both always refuse a missing
pane, and hold RUN_DIR/locks/<tab>.lock across text, pause and Enter so two senders never
interleave; they wait up to 60 s ($TEAM_LOCK_WAIT), then exit 1. A message that went but could not
be logged exits 4.
A blocked pane (rex: a permission, question or sign-in prompt is open) is refused unless --force,
except a claude pane over rex or a cmux without a relay, whose message is not typed: a line typed
into an open prompt would answer it. Any other claude pane is refused, or held.
send --when-idle to a blocked pane, or a busy pi pane, holds the message instead, in
RUN_DIR/when-idle/<tab>/, and exits 0 saying so; minder.py sends it once the prompt is gone or the
pi pane is idle, and tells the orchestrator about one held over ten minutes. --when-idle to any
other pane sends at once, so older callers still work. A report to the orchestrator is held the
same way, without asking, while the run's minder runs. --held, the minder's delivery of a held
message, is refused (exit 1) at a blocked or busy pi pane and stays held; at any other busy pane it
is sent, so a message an earlier version held for a busy pane still goes. --force on a busy pane
that is not pi is no longer needed.
A claude, agy, codex, grok, cursor-agent or pi pane, idle or busy, whose prompt holds a draft (text
on its prompt row, not the hint an empty prompt shows) is never typed into, --force or not: the
message is held the same way, and --held is refused there (exit 1).

tally reads RUN_DIR/ledger.jsonl, one row per assignment: round, dataset, step, tab, model, started,
ended, outcome (pass|fail|escalated|abandoned; empty means still open), rework_rounds,
defects_found_later. To close an assignment, append a row with the same round, dataset, step, tab and
started; the last row for those keys wins. Counts must be numbers or null. Per tab and per step it prints assignments, open ones, first-try passes (pass
with 0 rework rounds, of the closed rows), mean rework rounds, defects that got past them and the
median minutes from started to ended.

tmux is `$TEAM_TMUX` (default `tmux`) with `-L <tmux_socket>`; cmux is `$TEAM_CMUX` (default
the app's own binary, `$CMUX_BUNDLED_CLI_PATH`, else `cmux`); rex is `$TEAM_REX` (default `rex`),
with `-S <rex_server>` for a remote roster. `$TEAM_PAUSE` is the seconds between text and Enter
(default 1), `$TEAM_VERIFY_WAIT` the seconds before a cmux or rex seat is read again, and before
clear reads a menu (default 3). Exit 0 ok, 1 refused or a problem found, 2 usage or environment,
3 sent, and the seat was not seen to take it: sending it again would send it twice.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import inbox
import pg
import rexcli
import roles
import secrets_hidden
import store
import wake

CLEAR = {
    "claude": "/clear",
    "codex": "/new",
    "agy": "/clear",
    "grok": "/clear",
    "cursor-agent": "/clear",
    "pi": "/new",
}
# Harnesses whose input keeps the last prompt as real text after a turn (captured live: Cursor's
# agent shows it in the box, and a typed `/` lands at its end). Their input is emptied with
# Ctrl-U before anything is typed, so a message is never glued to the last one.
KEEPS_LAST_PROMPT = {"cursor-agent"}
BUSY_TAIL = (
    8  # non-blank lines at the bottom of the pane that are searched for a busy shape
)
SPINNER = "[⠀-⣿]"  # braille spinner frames
# What a working pane looks like, per harness (captured live): a line matching one of these.
BUSY_LINE = {
    "claude": re.compile(r"esc to interrupt"),
    "codex": re.compile(
        rf" · Working · |^\s*(?:[•◦●○]|{SPINNER})\s+\S[^\n]*\([^)\n]*[•·]\s*esc to interrupt(?:\s*[•·][^)\n]*)?\)(?:\s*[•·][^\n]*)?\s*$|^\s*← for agents · esc to interrupt(?:\s|$)"
    ),
    "agy": re.compile(
        rf"^\s*{SPINNER}\s*\S|^\s*esc to cancel\s*$"
    ),  # "⣾  Reading file...", "⣻  Running command..."
    "grok": re.compile(rf"^\s*{SPINNER}"),
    # Cursor's agent: "⠘⠣ Running  88 tokens", a two-frame spinner then a word
    "cursor-agent": re.compile(rf"^\s*{SPINNER}{{1,2}}\s+[A-Z][a-z]+\b"),
    "pi": re.compile(
        rf"{SPINNER} Working\b"
    ),  # pi 1.5: "── ⠧ Working ───" over the prompt
}
# The menu a harness's clear command opens (captured live): a line that names it anywhere on screen,
# and the last menu as it must end the screen: the row Enter picks highlighted, no footer before its own.
CLEAR_MENU = {
    "codex": (  # 0.174.0: /new asks where the new conversation runs
        re.compile(r"Where should the new conversation run\?"),
        re.compile(
            r"Where should the new conversation run\?\n"
            r"\s*› 1\. Use current Git worktree[^\n]*\n"
            r"(?:(?![^\n]*enter select · esc back)[^\n]*\n)*?\s*enter select · esc back\Z"
        ),
    ),
    "agy": (  # /clear opens the command list with /clear alone in the prompt and first
        re.compile(r"enter Select · tab Complete"),
        re.compile(
            r"─+\n\s*> /clear\n\s*─+\n\s*> /clear\s{2,}[^\n]*\n"
            r"(?:(?![^\n]*enter Select · tab Complete)[^\n]*\n)*?\s*↑/↓ Navigate · enter Select · tab Complete\n"
            r"\s*esc to cancel[^\n]*\Z"
        ),
    ),
}
# Antigravity's prompt, empty, ending the screen (captured live). cmux can take it for an open dialog.
EMPTY_AGY = re.compile(
    r"─{3,}\n\s*>\n\s*─{3,}(?:\n\s*(?:● |─{3,}|esc to cancel|\? for shortcuts)[^\n]*)*\Z"
)
# Antigravity's inline feedback survey replaces its input box; sending "0" dismisses it.
AGY_SURVEY = re.compile(r"How's the CLI experience so far\?[^\n]*\n\s*\[1\][^\n]*\[0\]\s*Skip")
# The prompt row of each harness's input box, and what is typed in it: text there is someone's draft
# (captured live: codex 0.177 `› `, Grok Build 2.0 `│ ❯ … │`, Cursor's agent `→ `). Pi has no row
# mark: its input is the rows between the last two rules.
PROMPT_ROW = re.compile(r"^\s*[>❯]\s?(.*)$")
PROMPT_ROWS = {
    "codex": re.compile(r"^›\s?(.*)$"),
    "cursor-agent": re.compile(r"^\s*│?\s*[❯→]\s?(.*?)\s*│?$"),
}
RULE = re.compile(r"^─{3,}$")
# A rule, or the top of an input box drawn round the prompt (grok's `╭───╮`, captured live).
BORDER = re.compile(r"^[╭┌]?─{3,}[╮┐]?$")
# Text an empty prompt shows (captured live), which is no draft.
NO_DRAFT = {
    "claude": re.compile(r'^Try "'),
    "codex": re.compile(r"^Ask Codex to do anything$"),
    # Cursor's agent keeps the last prompt in its box: a line the team typed there is no draft. After a
    # plan it suggests `Approved. Implement the plan.` (captured live 2026-12-30)
    "cursor-agent": re.compile(
        r"^(?:Add a follow-up|Plan, search, build anything|\[from |Approved\. Implement the plan\.$)"
    ),
}
# A character that must never reach a pane: C0 controls except tab and newline, DEL, C1, LS and PS.
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\x80-\x9f\u2028\u2029]")
LOCK_WAIT = 60  # seconds to wait for another sender to finish in the same pane
MAX_LINE = 600  # a longer message goes to a file
# A Claude seat on Rex still gets one up to this long whole: in the run of 2026-12-24, 366 model calls did nothing
# but open message files, and 755 of its 764 were shorter. Its hooks hand over 9,000 characters at a time.
INLINE = 4000
# Claude Code takes a Stop hook whose error text holds one of these for a missing script, and wakes nobody.
NOT_WOKEN = ("No such file", "can't open")

ASSIGNMENT_KEY = (
    "round",
    "dataset",
    "step",
    "tab",
    "started",
)  # identifies one ledger assignment
OUTCOMES = ("pass", "fail", "escalated", "abandoned")
TRANSPORTS = ("tmux", "cmux", "cmux-tui", "rex")
TARGET_FIELD = {"cmux": "surface", "cmux-tui": "tab_title", "rex": "block"}  # else tmux_target
# discover: a seat title is letters then digits; the letters pick the harness.
SEAT_TITLE = re.compile(r"^([A-Za-z]+)[-_]?(\d+)$")
HARNESS_BY_PREFIX = {
    "opus": "claude",
    "sonnet": "claude",
    "haiku": "claude",
    "fable": "claude",
    "claude": "claude",
    "codex": "codex",
    "gpt": "codex",
    "gemini": "agy",
    "agy": "agy",
    "grok": "grok",
    "cursor": "cursor-agent",
}
LOG_EVENT = re.compile(r"^[A-Za-z0-9][\w .,-]{0,40}$")
TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates" / "team-run"


HELPERS = ("minder", "checker", "pr-queue", "board")  # the run's scripts: they record events and are no seat
LAUNCHER = "launcher"  # lane-start, sending what the user asked for at launch
READY_WAIT = 60  # seconds a launch prompt waits for the lead's input box: its CLI is still starting
UNSEEN = 3  # send's exit code for a message that went and was not seen to land
UNLOGGED = 4  # send's exit code for a message that went and could not be logged
WHEN_IDLE = "when-idle"  # RUN_DIR/when-idle/<tab>/<ns>.json: messages held for a blocked seat
QUEUED = " (queued, not delivered: it reads it after its current step)"  # a line typed into a busy pane
# What an idle Claude with no inbox waiter is told after the message typed to it.
UNHOOKED = (
    "This Claude seems to run without the team plugin, so no message, guard or secret hiding reaches it: tell your"
    " person to `/exit`, press up-arrow to this pane's launch line and add `--resume <session id>`."
)
# CLIs whose hooks/team_after.py and team_stop.py hand a seat its Rex inbox (inbox.take)
TAKES = ("codex", "agy", "grok", "cursor-agent", "pi")


class TeamError(Exception):
    """Usage or environment problem: exit 2."""


class EnterRefused(TeamError):
    """cmux refused the Enter after a typed line, as it does into an open dialog: exit 2."""


class Unlogged(TeamError):
    """The message went, but its record could not be written: exit 4."""


class Refused(Exception):
    """The action was refused or a problem was found: exit 1."""


# ---------------------------------------------------------------------------------------- roster


def harness_of(raw: dict[str, Any]) -> str:
    """A roster entry's harness: its command's program (/opt/homebrew/bin/claude is claude), else its cli."""
    first = (str(raw.get("command") or "").split() or [""])[0]
    return Path(first).name if first else str(raw.get("cli") or "")


class Agent:
    def __init__(
        self, raw: dict[str, Any], key: str | None = None, transport: str = "tmux"
    ):
        field = TARGET_FIELD.get(transport, "tmux_target")
        self.tab = str(raw.get("tab_title") or key or "")
        self.role = str(raw.get("role") or "agent")
        self.target = str(raw.get(field) or "")
        self.model = str(raw.get("model") or "")
        self.harness = harness_of(raw)
        if not self.tab or not self.target:
            raise TeamError(f"roster entry {key or raw!r} needs tab_title and {field}")


class Roster:
    def __init__(
        self,
        agents: list[Agent],
        socket: str,
        transport: str = "tmux",
        ssh: str | None = None,
    ):
        self.agents, self.socket, self.transport = agents, socket, transport
        self.ssh = (
            ssh  # the host the seats run on, when orchestra started them with cmux ssh
        )

    def find(self, tab: str) -> Agent:
        for a in self.agents:
            if a.tab == tab:
                return a
        raise TeamError(
            f"unknown tab {tab!r}; tabs: {', '.join(a.tab for a in self.agents)}"
        )


def parse_roster(data: Any) -> Roster:
    transport = "tmux"
    if isinstance(data, list):
        raws, socket = [(None, r) for r in data], "default"
    elif isinstance(data, dict) and isinstance(data.get("agents"), dict):
        raws, socket = list(data["agents"].items()), data.get("tmux_socket")
    elif isinstance(data, dict) and isinstance(data.get("agents"), list):
        raws, socket = [(None, r) for r in data["agents"]], data.get("tmux_socket")
    else:
        raise TeamError(
            "agents.json is neither a list of agents nor an object with `agents`"
        )
    if isinstance(data, dict):
        transport = str(data.get("transport") or "tmux")
        if transport not in TRANSPORTS:
            raise TeamError(
                f"agents.json transport {transport!r} is not one of {', '.join(TRANSPORTS)}"
            )
    if not all(isinstance(r, dict) for _, r in raws) or not raws:
        raise TeamError("agents.json has no agent objects")
    if transport == "cmux-tui":  # its "socket" is the cmux-tui session the tabs live in
        socket = data.get("tui_session") or "main"
    if transport == "rex":  # its "socket" is the Rex host the seats run on ("" is this one)
        socket = data.get("rex_server") or ""
    ssh = data.get("ssh") if isinstance(data, dict) else None
    return Roster(
        [Agent(r, k, transport) for k, r in raws],
        str(socket if transport == "rex" else (socket or "default")),
        transport,
        str(ssh) if ssh else None,
    )


def read_roster(path: Path, label: str | None = None) -> tuple[bytes, Any]:
    """The roster file's bytes and their parsed JSON, from one read."""
    label = label or str(path)
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise TeamError(f"cannot read {label}: {e.strerror}")
    try:
        return raw, json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise TeamError(f"{label} is not JSON: {e}")


def fetch_roster(spec: str, host: str | None) -> tuple[bytes, Any, str]:
    """The roster at `spec`: the local file if it exists here, else scp from `host` (the path as it
    is on that box). Returns the bytes, their parsed JSON and where they came from."""
    home = str(Path.home()).rstrip("/")
    if spec == "~" or spec.startswith("~/"):
        local, remote = Path(spec).expanduser(), spec
    elif home and spec.startswith(home + "/"):
        local, remote = Path(spec), "~/" + spec[len(home) + 1 :]
    else:
        local, remote = Path(spec), spec
    if local.is_file() or not host:
        raw, data = read_roster(local)
        return raw, data, str(local)
    origin = f"{host}:{remote}"
    with tempfile.TemporaryDirectory(prefix="team-") as tmp:
        dest = Path(tmp) / "agents.json"
        try:
            proc = subprocess.run(
                ["scp", "-q", origin, str(dest)],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError as e:
            raise TeamError(f"cannot run scp: {e.strerror}")
        if proc.returncode != 0:
            tail = (proc.stderr or "").strip()[-400:]
            raise TeamError(
                f"cannot fetch {origin}: {tail or f'scp exited {proc.returncode}'}"
            )
        raw, data = read_roster(dest, origin)
    return raw, data, origin


def load_roster(path: Path) -> Roster:
    return parse_roster(read_roster(path)[1])


def run_roster(run: Path) -> Roster:
    """The run's team: agents.json, or the run's seats in Postgres."""
    st = store.store_for(run)
    if not st.pg:
        return load_roster(run / "agents.json")
    data = st.roster_data()
    if not data or not data.get("agents"):
        raise TeamError(f"run {run.name} has no seats in its store; start the team first")
    return parse_roster(data)


# ------------------------------------------------------------------------------------------ tmux


class Tmux:
    def __init__(self, socket: str):
        # a path (cmux local-tmux's ~/.cmux/local-tmux/server.sock) is -S, a bare name is -L
        flag = "-S" if "/" in socket else "-L"
        self.base = shlex.split(os.environ.get("TEAM_TMUX") or "tmux") + [flag, socket]

    def run(self, *args: str) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                self.base + list(args), check=False, capture_output=True, text=True
            )
        except FileNotFoundError:
            raise TeamError(f"tmux not found: {self.base[0]}")

    def capture(self, target: str, lines: int) -> str | None:
        """The pane's last `lines` rows, or None when the pane cannot be read (missing)."""
        if (
            self.run("display-message", "-p", "-t", target, "#{pane_id}").returncode
            != 0
        ):
            return None
        r = self.run("capture-pane", "-p", "-t", target, "-S", f"-{lines}")
        return r.stdout if r.returncode == 0 else None

    def empty(self, target: str) -> None:
        """Clear the prompt's input line (Ctrl-U)."""
        if self.run("send-keys", "-t", target, "C-u").returncode != 0:
            raise TeamError(f"tmux send-keys C-u failed for {target}")

    def enter(self, target: str, force: bool = False) -> bool:
        """Press Enter; True when it went in. Only cmux refuses one, so `force` means nothing here."""
        return self.run("send-keys", "-t", target, "Enter").returncode == 0

    def press(self, target: str, key: str) -> bool:
        """Send a single keystroke without Enter."""
        return self.run("send-keys", "-t", target, "-l", "--", key).returncode == 0

    def type_line(self, target: str, text: str, sleep: Callable[[float], None]) -> None:
        """Text, a pause, then Enter as its own call."""
        if self.run("send-keys", "-t", target, "-l", "--", text).returncode != 0:
            raise TeamError(f"tmux send-keys failed for {target}")
        sleep(float(os.environ.get("TEAM_PAUSE") or 1.0))
        if not self.enter(target):
            raise TeamError(f"tmux send-keys Enter failed for {target}")

    def guard(self, agent: Agent) -> None:
        """tmux has no caller surface to protect."""

    def deliver(
        self,
        agent: Agent,
        line: str,
        state: str,
        sender: str,
        sleep: Callable[[float], None],
    ) -> tuple[str, bool]:
        """Type the line; a busy pane's CLI queues it for after its current step. Returns the note
        and False (no problem)."""
        empty_input(self, agent)
        self.type_line(agent.target, line, sleep)
        return (QUEUED if state == "busy" else ""), False


def cmux_base(var: str) -> list[str]:
    """The cmux command: what `$var` holds, else the app's own binary (cmux gives every surface its
    path, and an older install may come first on PATH), else `cmux`."""
    own = os.environ.get("CMUX_BUNDLED_CLI_PATH")
    return shlex.split(os.environ.get(var) or "") or ([own] if own else ["cmux"])


class Cmux:
    def __init__(self, relay: bool = False):
        self.base = cmux_base("TEAM_CMUX")
        self._caller: str | None | bool = False  # False: not looked up yet
        # Seats on another Mac (a `cmux ssh` workspace) are hosted by its cmux-tui, whose Claude
        # hooks are not this cmux's, so they get the line typed, never an agent message.
        self.relay = relay

    def run(self, *args: str) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                self.base + list(args), check=False, capture_output=True, text=True
            )
        except FileNotFoundError:
            raise TeamError(f"cmux not found: {self.base[0]}")

    def capture(self, target: str, lines: int) -> str | None:
        """The surface's last `lines` rows, or None when the surface cannot be read (missing)."""
        r = self.run("read-screen", "--surface", target, "--lines", str(lines))
        return r.stdout if r.returncode == 0 else None

    def caller(self) -> str | None:
        """The caller's own surface ref, from `cmux tree --json` (None outside cmux)."""
        if self._caller is False:
            r = self.run("tree", "--json")
            try:
                caller = (
                    json.loads(r.stdout).get("caller") if r.returncode == 0 else None
                )
            except ValueError:
                caller = None
            self._caller = (
                (caller or {}).get("surface_ref") if isinstance(caller, dict) else None
            )
        return self._caller or None

    def empty(self, target: str) -> None:
        """Clear the prompt's input line (Ctrl-U)."""
        if self.run("send-key", "--surface", target, "ctrl+u").returncode != 0:
            raise TeamError(f"cmux send-key ctrl+u failed for {target}")

    def enter(self, target: str, force: bool = False) -> bool:
        """Press Enter; True when cmux took it. cmux refuses one into an open dialog unless forced."""
        flag = ["--force"] if force else []
        return self.run("send-key", *flag, "--surface", target, "enter").returncode == 0

    def press(self, target: str, key: str) -> bool:
        """Send a single keystroke into a prompt or inline widget without Enter."""
        return self.run("send", "--surface", target, "--force", "--", key).returncode == 0

    def guard(self, agent: Agent) -> None:
        """Never type into the caller's own surface (a /clear there clears the sender)."""
        if self.caller() and agent.target == self.caller():
            raise Refused(f"{agent.tab}: {agent.target} is your own surface")

    def type_line(
        self,
        target: str,
        text: str,
        sleep: Callable[[float], None],
        paste: bool = True,
        force: bool = False,
    ) -> subprocess.CompletedProcess:
        """Text (pasted, so no escape is read), a pause, then Enter as its own call. Returns the
        send's result when cmux refused it (a draft or dialog in the prompt), else raises on error.
        `force` is for a prompt known to be empty; a slash command's Enter is never forced here,
        since it may land on the menu it opens (settle_menu)."""
        flags = [*(["--force"] if force else []), *(["--paste"] if paste else [])]
        r = self.run("send", "--surface", target, *flags, "--", text)
        if r.returncode != 0:
            return r
        sleep(float(os.environ.get("TEAM_PAUSE") or 1.0))
        if not self.enter(target, force=force and paste):
            raise EnterRefused(f"cmux send-key enter failed for {target}")
        return r

    def empty_agy(self, agent: Agent) -> bool:
        """Whether this is an Antigravity seat at an empty prompt."""
        text = self.capture(agent.target, 60) if agent.harness == "agy" else None
        return bool(EMPTY_AGY.search("\n".join(nonblank(text or ""))))

    def post(self, agent: Agent, line: str, sender: str) -> str:
        """A cmux agent message, delivered by the seat's own hooks; the text is a plain argument
        after `--` (stdin `-` lost bodies). Returns the message id."""
        r = self.run(
            "agent", "message", agent.target, "--from", sender, "--json", "--", line
        )
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "").strip()[-300:]
            raise Refused(f"{agent.tab}: cmux agent message failed: {tail}")
        try:
            return str(json.loads(r.stdout).get("id") or "")
        except (ValueError, AttributeError):
            return ""

    def inbox(self, target: str, limit: int = 50) -> list[dict[str, Any]] | None:
        """The surface's agent messages, newest first; None when cmux cannot list them."""
        r = self.run(
            "agent", "inbox", "--surface", target, "--limit", str(limit), "--json"
        )
        if r.returncode != 0:
            return None
        try:
            data = json.loads(r.stdout)
        except ValueError:
            return None
        msgs = data if isinstance(data, list) else (data or {}).get("messages")
        return [m for m in msgs or [] if isinstance(m, dict)]

    def deliver(
        self,
        agent: Agent,
        line: str,
        state: str,
        sender: str,
        sleep: Callable[[float], None],
    ) -> tuple[str, bool]:
        """Claude seats, and busy codex seats, get a cmux agent message: a Claude hook wakes an
        idle session, and a busy one takes it at its next step; nothing is typed. Codex hooks
        cannot wake an idle session, so an idle codex (and any other harness) gets the line
        typed. Returns the note for the output line, and whether it shows a problem."""
        wait = float(os.environ.get("TEAM_VERIFY_WAIT") or 3.0)
        if not self.relay and (
            agent.harness == "claude" or (agent.harness == "codex" and state == "busy")
        ):
            mid = self.post(agent, line, sender)
            sleep(wait)
            msg = next(
                (m for m in self.inbox(agent.target) or [] if m.get("id") == mid), None
            )
            got = (msg or {}).get("state") or "unknown"
            short = mid[:8] or "?"
            if got in ("delivered", "read"):
                return f" (cmux message {short}, {got})", False
            if got == "failed":
                why = (msg or {}).get("failure_reason") or "no reason given"
                raise Refused(f"{agent.tab}: cmux message {short} failed: {why}")
            if state == "busy":
                return (
                    f" (cmux message {short}, {got}: it takes it at its next step)",
                    False,
                )
            note = (
                f" (cmux message {short}, still {got} after {wait:g}s: the seat has not taken it."
                " Its Claude may not run through cmux's wrapper, or a permission or question"
                f" prompt is open; peek {agent.tab})"
            )
            return note, True
        empty_input(self, agent)
        busy_agy = agent.harness == "agy" and state == "busy"  # cmux reads its turn as an open dialog
        r = self.type_line(agent.target, line, sleep, force=busy_agy or self.empty_agy(agent))
        if r.returncode != 0:  # cmux refuses to type over a draft or into a dialog
            tail = (r.stderr or r.stdout or "").strip()[-200:]
            raise Refused(f"{agent.tab}: cmux would not type into its prompt: {tail}")
        return (QUEUED, False) if state == "busy" else after_typing(self, agent, sleep, wait, line)


class Tui(Tmux):
    """cmux-tui, which hosts the tabs of a `cmux ssh` workspace on the other Mac. Its CLI has no
    agent messages or tree, so a seat is found by its tab name and gets the line written into its
    terminal, then Enter, as with tmux."""

    def __init__(self, roster: Roster):
        self.base = shlex.split(os.environ.get("TEAM_CMUX_TUI") or "cmux-tui")
        if (
            roster.transport == "cmux-tui"
        ):  # a named session, reachable from any shell there
            self.base += ["--session", roster.socket]
        self.tab_of = {a.target: a.tab for a in roster.agents}
        self._terms: dict[str, str] | None = None

    def run(self, *args: str) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                self.base + list(args), check=False, capture_output=True, text=True
            )
        except FileNotFoundError:
            raise TeamError(f"cmux-tui not found: {self.base[0]}")

    def term(self, target: str) -> str | None:
        """The cmux-tui terminal of the seat whose roster target this is."""
        if self._terms is None:
            r = self.run("--json", "tab", "list")
            try:
                tabs = json.loads(r.stdout) if r.returncode == 0 else []
            except ValueError:
                tabs = []
            self._terms = {
                str(t.get("name")): str(t.get("content_id"))
                for t in tabs
                if isinstance(tabs, list)
                if isinstance(t, dict) and t.get("content_kind") == "terminal"
            }
        return self._terms.get(self.tab_of.get(target, target))

    def capture(self, target: str, lines: int) -> str | None:
        term = self.term(target)
        if not term:
            return None
        r = self.run("terminal", term, "screen", "read")
        return "\n".join(r.stdout.splitlines()[-lines:]) if r.returncode == 0 else None

    def empty(self, target: str) -> None:
        """Clear the prompt's input line (Ctrl-U)."""
        term = self.term(target)
        if not term or self.run("terminal", term, "keys", "ctrl+u").returncode != 0:
            raise TeamError(f"cmux-tui ctrl+u failed for {term or target}")

    def enter(self, target: str, force: bool = False) -> bool:
        """Press Enter; True when it went in. Only cmux refuses one, so `force` means nothing here."""
        term = self.term(target)
        return (
            bool(term) and self.run("terminal", term, "keys", "enter").returncode == 0
        )

    def press(self, target: str, key: str) -> bool:
        """Send a single keystroke without Enter."""
        term = self.term(target)
        return bool(term) and self.run("terminal", term, "write", "--text", key).returncode == 0

    def type_line(self, target: str, text: str, sleep: Callable[[float], None]) -> None:
        term = self.term(target)
        if not term:
            raise TeamError(
                f"cmux-tui has no tab named {self.tab_of.get(target, target)}"
            )
        if self.run("terminal", term, "write", "--text", text).returncode != 0:
            raise TeamError(f"cmux-tui write failed for {term}")
        sleep(float(os.environ.get("TEAM_PAUSE") or 1.0))
        if not self.enter(target):
            raise TeamError(f"cmux-tui enter failed for {term}")

    def guard(self, agent: Agent) -> None:
        """Never type into the caller's own terminal."""
        own = os.environ.get("CMUX_TUI_TERMINAL_ID")
        if own and self.term(agent.target) == own:
            raise Refused(f"{agent.tab}: that is your own terminal")


class Rex:
    """Rex (superlogical.com/rex): a seat is a terminal block, addressed by its full block id,
    which Rex never reuses. A block id also names its session, so every call passes it as both
    -s and -b. With a roster `rex_server`, every call goes to that host (`rex -S HOST`).

    A Claude seat reports its own state to Rex (program status, OSC 7501), so busy and idle come
    from `program_status`, not from the screen. Rex has no agent messages, so a Claude seat gets
    its messages through the run's inbox (inbox.py), which the plugin's own hooks deliver: an idle
    Claude wakes for one, a busy one takes it at its next step. A busy seat on another CLI (TAKES)
    gets one too, taken by its own hooks; an idle or blocked one gets the line typed, and so does an
    idle Claude that runs without the hooks (unhooked)."""

    def __init__(self, server: str | None = None):
        self.base = shlex.split(os.environ.get("TEAM_REX") or "rex")
        if server:
            self.base += ["-S", server]
        self.relay = bool(server)

    def run(self, *args: str) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                self.base + list(args), check=False, capture_output=True, text=True
            )
        except FileNotFoundError:
            raise TeamError(f"rex not found: {self.base[0]}")

    def capture(self, target: str, lines: int) -> str | None:
        """The block's last `lines` rows, or None when the block cannot be read (missing)."""
        r = self.run("capture", "-s", target, "-b", target, "--trim")
        if r.returncode != 0:
            return None
        return "\n".join(r.stdout.splitlines()[-lines:])

    def program_state(self, target: str) -> str | None:
        """The state the program in the block reports (idle, working, done, blocked, error), or
        None when nothing reports one. Sub-records (with an `id`) are subagents; the seat's own
        record has none."""
        r = self.run("block", "call", "-s", target, "-b", target, "program_status")
        if r.returncode != 0:
            return None
        try:
            records = json.loads(r.stdout).get("records") or []
        except (ValueError, AttributeError):
            return None
        own = [x for x in records if isinstance(x, dict) and not x.get("id")]
        return str(own[0].get("state") or "") or None if own else None

    def caller(self) -> str | None:
        return os.environ.get("REX_BLOCK") or None

    def empty(self, target: str) -> None:
        """Clear the prompt's input line (Ctrl-U)."""
        if self.run("send-key", "-s", target, "-b", target, "ctrl+u").returncode != 0:
            raise TeamError(f"rex send-key ctrl+u failed for {target}")

    def enter(self, target: str, force: bool = False) -> bool:
        """Press Enter once. Rex has no dialog check, so `force` changes nothing."""
        return self.run("send-key", "-s", target, "-b", target, "enter").returncode == 0

    def press(self, target: str, key: str) -> bool:
        """Send a single keystroke without Enter."""
        return self.run("send", "-s", target, "-b", target, "--", key).returncode == 0

    def guard(self, agent: Agent) -> None:
        """Never type into the caller's own block (a /clear there clears the sender)."""
        if self.caller() and agent.target == self.caller():
            raise Refused(f"{agent.tab}: {agent.target} is your own block")

    def type_line(
        self, target: str, text: str, sleep: Callable[[float], None]
    ) -> subprocess.CompletedProcess:
        """The text exactly as given, a pause, then Enter as its own call."""
        r = self.run("send", "-s", target, "-b", target, "--", text)
        if r.returncode != 0:
            return r
        sleep(float(os.environ.get("TEAM_PAUSE") or 1.0))
        if not self.enter(target):
            raise TeamError(f"rex send-key enter failed for {target}")
        return r

    def takes(self, agent: Agent, run: Path) -> bool:
        """Whether the seat's own hooks take its inbox: its CLI's do, and over a remote Rex server only
        where they have made its lock in this run's inbox (they read files on their own host; another
        seat's lock shows nothing about this one's)."""
        return agent.harness in TAKES and (not self.relay or (run / "inbox" / f"{inbox.safe_name(agent.tab)}.lock").exists())

    def unhooked(self, agent: Agent, run: Path) -> bool:
        """Whether a Claude seat runs without this plugin's hooks: no inbox waiter lives, and its pane is
        not back at the shell, where a typed line would run as a command. Never over a remote Rex server,
        whose pids say nothing here."""
        if agent.harness != "claude" or self.relay or inbox.waiter_pid(run, agent.tab) is not None:
            return False
        return self.running(agent.target)

    def running(self, target: str) -> bool:
        """Whether the block's program runs: False when it is back at its shell, or cannot be read."""
        r = self.run("block", "call", "-s", target, "-b", target, "process")
        try:
            return r.returncode == 0 and not rexcli.program_exited(json.loads(r.stdout))
        except (ValueError, AttributeError):
            return False

    def deliver(
        self,
        agent: Agent,
        line: str,
        state: str,
        sender: str,
        sleep: Callable[[float], None],
        run: Path | None = None,
        whole: str | None = None,
    ) -> tuple[str, bool]:
        """A Claude seat, or a busy one whose hooks take the inbox, gets an inbox message; anything
        else, an idle Claude without the hooks too, gets the line typed, and so does every seat with no `run`.
        `whole` is the text a Claude's inbox gets in place of a pointer line. Returns the note for the output line,
        and whether it shows a problem."""
        wait = float(os.environ.get("TEAM_VERIFY_WAIT") or 3.0)
        claude, typed = agent.harness == "claude", ""
        if run is not None and (claude or (self.takes(agent, run) and (state == "busy" or inbox.in_cooldown(run, agent.tab)))):
            mid = inbox.post(run, agent.tab, sender, (whole or line) if claude else secrets_hidden.hide(line))
            sleep(wait)
            msg = inbox.state_of(run, agent.tab, mid) or {}
            got, short = str(msg.get("state") or "unknown"), mid[:8]
            if got in ("delivered", "read"):
                return f" (message {short}, {got})", False
            if got == "failed":
                why = msg.get("failure_reason") or "no reason given"
                raise Refused(f"{agent.tab}: message {short} failed: {why}")
            if inbox.in_cooldown(run, agent.tab):
                return self.unseen(agent, run, state, got, short, wait)
            if claude and (state != "idle" or not self.unhooked(agent, run)):
                return self.unseen(agent, run, state, got, short, wait)
            # its turn ended before a hook took it, or it has no hooks, and only a typed line wakes it; not
            # into a draft, where the minder types it once the draft is gone
            typable = pane_state(self, agent) == "idle" and dismiss_survey(self, agent, sleep) and not draft(self, agent)
            if claude and not typable:
                return self.unseen(agent, run, state, got, short, wait)
            if not typable or not inbox.withdraw(run, agent.tab, mid):
                return f" (message {short}, {got}: it takes it at its next tool call)", False
            if claude:
                line = secrets_hidden.hide(f"{line} {UNHOOKED}")
            # a Claude's failed send is not queued again: its sender is told, and the minder keeps what it joined
            state, typed = "idle", "" if claude else mid
        if state == "idle" and not dismiss_survey(self, agent, sleep):
            if run is not None and typed:
                inbox.requeue(run, agent.tab, typed)
            raise Refused(f"{agent.tab}: survey prompt open")
        try:
            empty_input(self, agent)
            r = self.type_line(agent.target, line, sleep)
        except TeamError:
            if run is not None and typed:
                inbox.requeue(run, agent.tab, typed)
            raise
        if r.returncode != 0:
            if run is not None and typed:
                inbox.requeue(run, agent.tab, typed)
            tail = (r.stderr or r.stdout or "").strip()[-200:]
            raise Refused(f"{agent.tab}: rex would not type into its block: {tail}")
        return (QUEUED, False) if state == "busy" else after_typing(self, agent, sleep, wait, line)

    @staticmethod
    def unseen(agent: Agent, run: Path, state: str, got: str, short: str, wait: float) -> tuple[str, bool]:
        """The note for a Claude seat's message still queued after the wait."""
        if inbox.in_cooldown(run, agent.tab):
            return f" (message {short}, {got}: seat is in StopFailure cooldown)", False
        if state in ("busy", "blocked"):
            return f" (message {short}, {got}: it takes it at its next step)", False
        why = (
            "no inbox waiter is running: its Claude is running without this plugin's hooks, or has exited"
            if not inbox.waiter_pid(run, agent.tab)
            else "a permission or question prompt may be open"
        )
        return (
            f" (message {short}, still {got} after {wait:g}s: the seat has not taken it;"
            f" {why}; peek {agent.tab})",
            True,
        )


def empty_input(term: Tmux | Cmux | Rex, agent: Agent) -> None:
    """Empty the seat's input first when its harness keeps the last prompt there. Not on Grok's start
    screen, where the same ctrl+u loads another CLI's last session into the seat."""
    if agent.harness in KEEPS_LAST_PROMPT:
        screen = " ".join((term.capture(agent.target, 60) or "").split())
        if "ctrl+u to resume" not in screen:
            term.empty(agent.target)


def terminal(roster: Roster) -> Tmux | Cmux | Rex:
    if roster.transport == "rex":
        return Rex(roster.socket or None)
    if roster.transport == "cmux-tui":
        return Tui(roster)
    if roster.transport == "cmux":
        # on the seats' host, inside a cmux ssh tab, cmux-tui hosts the seats and no cmux CLI exists
        if roster.ssh and os.environ.get("CMUX_TUI_SOCKET"):
            return Tui(roster)
        return Cmux(relay=bool(roster.ssh))
    return Tmux(roster.socket)


def nonblank(text: str) -> list[str]:
    return [ln.rstrip() for ln in text.splitlines() if ln.strip()]


def shows_box(term: Tmux | Cmux | Rex, agent: Agent, sleep: Callable[[float], None], wait: int) -> bool:
    """Whether the seat's CLI shows its input box within `wait` seconds. A missing pane is not waited for.
    Over Rex the CLI must also run: one that exited leaves its box on the screen, above a shell that would run
    the line."""
    for left in range(wait, -1, -1):
        if term.capture(agent.target, 60) is None:
            return True
        if last_said(term, agent) is not None and (not isinstance(term, Rex) or term.running(agent.target)):
            return True
        if left:
            sleep(1)
    return False


def after_typing(
    term: Cmux | Rex, agent: Agent, sleep: Callable[[float], None], wait: float, line: str = ""
) -> tuple[str, bool]:
    """The note for a line just typed to an idle seat, and whether it shows a problem. When the seat is still
    idle with that line in its box, Enter is pressed once more: Pi dropped the first on 7 of 62 lines
    (2026-12-22), and the list a slash command opens can take it. Only on a line of ours, which starts `[from ` or
    is the command in `line`, never on a menu's row or a person's text. A long line can scroll its first row out of
    Codex's box (2026-12-30), which then marks the row it shows with ↑: 20 or more characters of `line` there count
    too. An open menu's row has no such mark, and a shorter one could be a person's text."""
    sleep(wait)
    row = drafted(term, agent)
    text = row.removesuffix("↑").rstrip()
    scrolled = text != row and len(text) >= 20 and text in line
    ours = scrolled or row.startswith("[from ") or (row.startswith("/") and line.startswith(row))
    if ours and pane_state(term, agent) == "idle" and term.enter(agent.target):
        sleep(wait)
    if pane_state(term, agent) not in ("busy", "blocked"):
        return " (typed, but it still looks idle: peek to check it started)", True
    return " (typed, started)", False


def survey_open(term: Tmux | Cmux | Rex, agent: Agent, screen: list[str] | None = None) -> bool:
    """Whether an Antigravity CLI inline feedback survey is shown in the bottom 6 nonblank lines,
    with no prompt row below it (the live survey replaces agy's input box)."""
    if agent.harness != "agy":
        return False
    if screen is None:
        screen = nonblank(term.capture(agent.target, 60) or "")
    tail = "\n".join(screen[-6:])
    matches = list(AGY_SURVEY.finditer(tail))
    if not matches:
        return False
    after = tail[matches[-1].end():].splitlines()
    return not any(PROMPT_ROW.match(ln) for ln in after)


def dismiss_survey(term: Tmux | Cmux | Rex, agent: Agent, sleep: Callable[[float], None]) -> bool:
    """Dismiss an open Antigravity CLI inline feedback survey with '0'; True when none remains."""
    if not survey_open(term, agent):
        return True
    if not term.press(agent.target, "0"):
        return False
    sleep(float(os.environ.get("TEAM_PAUSE") or 1.0))
    return not survey_open(term, agent)


def draft(term: Tmux | Cmux | Rex, agent: Agent) -> bool:
    """Whether a seat's input box holds text someone is typing: a line typed there would join it."""
    return bool(drafted(term, agent))


def drafted(term: Tmux | Cmux | Rex, agent: Agent) -> str:
    """The first row of the text in a seat's input box, "" when it is empty: its last prompt row near the
    bottom of the screen (pi: the first row between its last two rules); the text an empty prompt shows is no
    draft."""
    harness = "cursor-agent" if agent.harness == "grok" else agent.harness
    # the whole screen, bottom up: a draft of a few lines pushes its first row (pi: the box's upper rule)
    # past the last few lines, and anything older on the screen is above the input box
    screen = nonblank(term.capture(agent.target, 60) or "")
    if harness == "agy" and survey_open(term, agent, screen):
        return ""
    if harness == "pi":
        rules = [i for i, ln in enumerate(screen) if RULE.match(ln.strip())]
        return screen[rules[-2] + 1].strip() if len(rules) >= 2 and rules[-1] - rules[-2] > 1 else ""
    row = PROMPT_ROWS.get(harness, PROMPT_ROW)
    for ln in reversed(screen):
        if m := row.match(ln):
            text = m.group(1).strip()
            hint = NO_DRAFT.get(harness)
            return "" if hint and hint.match(text) else text
    return ""


def last_said(term: Tmux | Cmux | Rex, agent: Agent) -> str | None:
    """The last line a seat's CLI printed above its input box (its own lines left out): what its turn
    ended on. None when its screen cannot be read or shows no input box."""
    text = term.capture(agent.target, 60)
    if text is None:
        return None
    harness = "cursor-agent" if agent.harness == "grok" else agent.harness
    screen = nonblank(text)
    if harness == "pi":  # its box is between its last two rules
        rules = [i for i, ln in enumerate(screen) if RULE.match(ln.strip())]
        box = rules[-2] if len(rules) >= 2 else None
    else:
        row = PROMPT_ROWS.get(harness, PROMPT_ROW)
        box = next((i for i in reversed(range(len(screen))) if row.match(screen[i])), None)
    if box is None:
        return None
    above = [ln.strip() for ln in screen[:box] if not BORDER.match(ln.strip())]
    return above[-1] if above else ""


def pane_state(tmux: Tmux | Cmux | Rex, agent: Agent) -> str:
    text = tmux.capture(agent.target, 60)
    if text is None:
        return "missing"
    if isinstance(tmux, Rex):
        reported = tmux.program_state(agent.target)
        if reported == "blocked":  # a permission, question or sign-in prompt is open
            return "blocked"
        # Only Claude's report says busy or idle: an Antigravity seat's still said "working" 10 hours
        # after a network error (2026-12-28). Every other seat, and one with no report, is read from its screen.
        if agent.harness == "claude" and reported == "working":
            return "busy"
        if agent.harness == "claude" and reported in ("idle", "done", "error"):
            return "idle"
    shape = BUSY_LINE.get(agent.harness)
    tail = nonblank(text)[-BUSY_TAIL:]
    return "busy" if shape and any(shape.search(ln) for ln in tail) else "idle"


def menu_state(tmux: Tmux | Cmux, agent: Agent) -> str:
    """The seat's clear menu on screen: "" for none, "wanted" when it ends the screen with the row
    Enter picks highlighted, else "other" (another row highlighted, or the menu quoted above output)."""
    seen, ends = CLEAR_MENU[agent.harness]
    text = tmux.capture(agent.target, 60)
    if text is None:
        raise Refused(f"{agent.tab}: pane {agent.target} is missing")
    text = "\n".join(nonblank(text))
    if not seen.search(text):
        return ""
    return "wanted" if ends.search(text) else "other"


def settle_menu(
    tmux: Tmux | Cmux,
    agent: Agent,
    sleep: Callable[[float], None],
    refused: EnterRefused | None = None,
) -> None:
    """Read the screen once after a clear command's Enter. A menu its command opened gets one more
    Enter (forced into cmux's dialog), only with the row Enter picks highlighted at the end of the
    screen; any other menu, or one still up after it, is Refused. `refused` is cmux's refusal of the
    first Enter, raised when no menu explains it."""
    if agent.harness not in CLEAR_MENU:
        if refused:
            raise refused
        return
    wait = float(os.environ.get("TEAM_VERIFY_WAIT") or 3.0)
    sleep(wait)
    state = menu_state(tmux, agent)
    if state == "wanted":
        if not tmux.enter(agent.target, force=True):
            raise TeamError(f"{agent.tab}: Enter on its menu failed for {agent.target}")
        sleep(wait)
        if menu_state(tmux, agent):
            raise Refused(
                f"{agent.tab}: did not finish: its menu is still up after Enter; peek {agent.tab}"
            )
    elif state:
        raise Refused(
            f"{agent.tab}: did not finish: its menu is up without the wanted row highlighted at the"
            f" end of the screen, so no Enter was pressed; peek {agent.tab}"
        )
    elif refused:
        raise refused


def safe_name(tab: str) -> str:
    """A tab name that is safe as a file name (lock and message files)."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", tab)


def check_line(text: str, what: str) -> None:
    m = CONTROL.search(text)
    if m:
        raise TeamError(f"{what} holds control character U+{ord(m.group()):04X}")


def check_pane(
    tmux: Tmux,
    agent: Agent,
    force: bool,
    queue_ok: bool = False,
    busy_ok: bool = False,
    hint: str = "wait for its reply or pass --force",
) -> str:
    """The pane's state. Missing is refused. Busy too, unless forced, queue_ok or busy_ok (send:
    every harness queues a line that comes during a turn). Blocked, unless forced or queue_ok,
    which is for a message that is not typed: a typed line would answer the open prompt."""
    state = pane_state(tmux, agent)
    if state == "missing":
        raise Refused(f"{agent.tab}: pane {agent.target} is missing")
    if state == "busy" and not (force or queue_ok or busy_ok):
        raise Refused(f"{agent.tab}: busy; {hint}")
    if state == "blocked" and not (force or queue_ok):
        raise Refused(f"{agent.tab}: a prompt is open in it; peek, answer it, or pass --force")
    return state


@contextlib.contextmanager
def pane_lock(run: Path, tab: str):
    """Exclusive per-tab lock so two senders cannot interleave keystrokes in one pane."""
    locks = run / "locks"
    try:
        locks.mkdir(parents=True, exist_ok=True)
        f = (locks / f"{safe_name(tab)}.lock").open("a")
    except OSError as e:
        raise TeamError(f"{tab}: cannot take the pane lock: {e.strerror}")
    wait = float(os.environ.get("TEAM_LOCK_WAIT") or LOCK_WAIT)
    with f:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Refused(
                        f"{tab}: another sender held the pane lock for {wait:g}s"
                    )
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ---------------------------------------------------------------------------------------- commands


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def cmd_roster(roster: Roster, args: argparse.Namespace) -> int:
    rows = [
        {
            "tab": a.tab,
            "role": a.role,
            "harness": a.harness,
            "model": a.model,
            "target": a.target,
        }
        for a in roster.agents
    ]
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print(
            table(
                ["tab", "role", "harness", "model", "target"],
                [list(r.values()) for r in rows],
            )
        )
    return 0


def cmd_status(roster: Roster, args: argparse.Namespace) -> int:
    tmux = terminal(roster)
    states = [(a.tab, pane_state(tmux, a)) for a in roster.agents]
    print(table(["tab", "state"], [list(s) for s in states]))
    return 1 if any(s == "missing" for _, s in states) else 0


def cmd_send(
    roster: Roster, args: argparse.Namespace, sleep: Callable[[float], None]
) -> int:
    agent, tmux = roster.find(args.tab), terminal(roster)
    message = sys.stdin.read() if args.message == "-" else args.message
    message = message.strip().replace("\r\n", "\n").replace("\r", "\n")
    if not message:
        raise TeamError("empty message")
    sender = secrets_hidden.hide(
        args.sender
        or args.acting
        or os.environ.get("TEAM_FROM")
        or os.environ.get("TEAM_SEAT")  # set in every tab orchestra.py started
        or "orchestrator"
    )
    check_line(sender, "sender")
    if args.log is not None:
        label = secrets_hidden.hide(args.log)  # before it is cut, held or logged
        args.log = fit_label(label)
        check_log(Path(args.run), sender, args.log, " ".join(message.split()), args.pr)
    to_file = "\n" in message or len(message) > MAX_LINE
    if not to_file:
        check_line(f"[from {sender}] {message}", "message")
    message = secrets_hidden.hide(message)
    to_file = to_file or len(message) > MAX_LINE  # a mask can be longer than the secret
    # a slash command runs only when it is typed as the user wrote it: not in an inbox, not after a [from ...].
    # --from is no permission check: every seat is the same user and can type into any pane with `rex send`
    command = sender == LAUNCHER and message.startswith("/")
    head = message.split()[0] if command else f"[from {sender}]"
    run, file, whole = Path(args.run), None, None
    if sender not in HELPERS:  # a script has no prompt of its own, only the tab it was started from
        tmux.guard(agent)
    rex = isinstance(tmux, Rex)
    if getattr(tmux, "relay", False) and (to_file or (rex and agent.harness == "claude")):
        # the seats read files on their own host: there, or in a folder both machines share, the
        # hooks of Rex seats have made locks in this run's inbox
        if not any((run / "inbox").glob("*.lock")):
            raise Refused(
                f"{agent.tab}: it runs on {roster.socket if rex else roster.ssh} and cannot read files in {run}; "
                "send from that host, with the run folder it was started with"
            )
    if sender == LAUNCHER and not shows_box(tmux, agent, sleep, 0 if args.held else READY_WAIT):  # a retry checks once
        if args.held:
            raise Refused(f"{agent.tab}: its CLI shows no input box yet")
        path = hold(run, {"to": agent.tab, "from": sender, "text": message, "log": args.log, "pr": args.pr})
        print(f"held for {agent.tab}: sent once its CLI shows an input box ({path})")
        return 0
    with pane_lock(run, agent.tab):
        # agy, Grok, Cursor and Codex queue what comes in during a turn, so a busy pane is not
        # refused: Claude takes a message (a cmux message or Rex inbox file waits for its next step,
        # tmux queues the typed line), over cmux a busy codex takes a message when its turn stops
        # (not through a relay, which types it), over Rex the others take an inbox file at their next
        # tool call, and elsewhere they queue the typed line. Pi is not shown to queue a typed line,
        # so a busy pi outside Rex is held or refused as before. A missing pane, and a blocked
        # one (an open prompt a typed line would answer), are refused. A blocked pane gets a
        # message only where nothing is typed: a Rex inbox file, or a cmux message.
        queues = agent.harness != "pi" or (isinstance(tmux, Rex) and tmux.takes(agent, run))
        untyped = agent.harness == "claude" and (
            (rex and not command) or (isinstance(tmux, Cmux) and not tmux.relay)
        )
        # A blocked pane (an open prompt) is not typed into: a line would answer the prompt. With
        # --when-idle, or for a seat's report to the orchestrator while a minder is there to send
        # it, the message is held instead and the minder sends it once the prompt is gone; the
        # minder's delivery of a held one (--held) leaves it held, with its age, instead. Not the
        # run's scripts' notes: they come again, so held they would stack, and the minder's count
        # would call its own notes late.
        report = agent.role == "orchestrator" and sender not in HELPERS and not args.held
        wait = args.when_idle or (report and minded(run))
        state = check_pane(tmux, agent, args.force, queue_ok=untyped or wait, busy_ok=queues)
        if wait and not (untyped or args.force) and (state == "blocked" or (state == "busy" and not queues)):
            row = {"to": agent.tab, "from": sender, "text": message, "log": args.log, "pr": args.pr}
            until = "its open prompt is gone" if state == "blocked" else "its pane is idle"
            print(f"held for {agent.tab}, {state}: sent once {until} ({hold(run, row)})")
            return 0
        # never typed onto someone's draft, idle or busy, forced or not (a busy codex over cmux, or a busy
        # Rex seat whose hooks take its inbox, gets a message; Rex.deliver checks the draft before typing)
        messaged = state == "busy" and (
            (isinstance(tmux, Cmux) and not tmux.relay and agent.harness == "codex")
            or (rex and not command and tmux.takes(agent, run))
        )
        if not (untyped or messaged) and state == "idle" and not dismiss_survey(tmux, agent, sleep):
            if args.held:
                raise Refused(f"{agent.tab}: survey prompt open")
            row = {"to": agent.tab, "from": sender, "text": message, "log": args.log, "pr": args.pr}
            hold(run, row)
            print(f"held: {agent.tab} has a survey prompt open; delivered when it is closed")
            return 0
        if not (untyped or messaged) and state in ("idle", "busy") and draft(tmux, agent):
            if args.held:
                raise Refused(f"{agent.tab}: its prompt holds a draft")
            row = {"to": agent.tab, "from": sender, "text": message, "log": args.log, "pr": args.pr}
            hold(run, row)
            print(f"held: {agent.tab} has a draft in its prompt; delivered when it is empty")
            return 0
        try:
            if to_file:
                msgs = run / "msgs"
                msgs.mkdir(parents=True, exist_ok=True)
                name = safe_name(agent.tab)
                file = msgs / f"{utc_stamp()}-{name}.md"
                n = 1
                while file.exists():
                    n += 1
                    file = msgs / f"{utc_stamp()}-{name}-{n}.md"
                line = f"{head} Message in {file.resolve()}; read it in full."
                check_line(line, "pointer line")
                file.write_text(message + "\n")
                if len(message) <= INLINE and not CONTROL.search(message) and not any(w in message for w in NOT_WOKEN):
                    whole = f"[from {sender}] {message}\n(also in {file.resolve()})"
            else:
                line = message if command else f"{head} {message}"
        except OSError as e:
            raise TeamError(f"{agent.tab}: cannot write the message file: {e.strerror}")
        if isinstance(tmux, Rex):
            note, problem = tmux.deliver(agent, line, state, sender, sleep, run=None if command else run, whole=whole)
        else:
            note, problem = tmux.deliver(agent, line, state, sender, sleep)

        entry = {
            "utc": utc_stamp(),
            "from": sender,
            "to": agent.tab,
            "chars": len(message),
            "text": message,
            "file": str(file.resolve()) if file else None,
            "how": note.strip(" ()") or "typed",
        }
        try:
            store.store_for(run).append_message(entry)
            if args.log is not None:
                write_log(run, sender, args.log, " ".join(message.split()), args.pr)
        except (OSError, pg.PgError) as e:
            raise Unlogged(f"sent, but cannot log the message: {e}")
    print(f"sent to {agent.tab}{note}" + (f" via {file}" if file else ""))
    if args.log is not None and args.log != label:
        print(f"logged as: {args.log}")
    return UNSEEN if problem else 0


def minded(run: Path) -> bool:
    """Whether a minder runs for this run, to send what is held: minder.py holds locks/minder.lock for as
    long as it lives, so a shared lock on it is refused. Taken and let go at once; a minder starting in that
    moment waits it out (minder.py)."""
    try:
        f = (run / "locks" / "minder.lock").open("r")
    except OSError:  # no minder has started here
        return False
    with f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
    return False


def hold(run: Path, row: dict[str, Any]) -> Path:
    """Keep message `row` for its busy seat; minder.py sends it once the seat's pane is idle."""
    d = run / WHEN_IDLE / safe_name(row["to"])
    try:
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{time.time_ns()}.json"
        part = path.with_suffix(".part")  # minder.py reads *.json: the name appears only once written
        part.write_text(json.dumps(row) + "\n")
        part.replace(path)
    except OSError as e:
        raise TeamError(f"{row['to']}: cannot hold the message: {e.strerror}")
    wake.nudge(run, "minder", b"m")
    return path


def cmd_assign(
    roster: Roster, args: argparse.Namespace, sleep: Callable[[float], None]
) -> int:
    """Give a seat a ticket it may take: clear it, then one message with all it needs to start."""
    import board  # it imports this module

    run, agent = Path(args.run), roster.find(args.tab)
    events = board.read_events(run)[0]
    tickets = board.fold(events)
    t = tickets.get(args.id)
    picks = [e for e in events if str(e["id"]) == args.id and e["op"] in ("take", "reassign")]
    # `board reassign` already gave it to this seat: deliver it, with no take.
    given = bool(
        t and t["state"] == "taken" and t["seat"] == agent.tab
        and picks and picks[-1]["op"] == "reassign" and picks[-1].get("to") == agent.tab
    )  # fmt: skip
    sender = secrets_hidden.hide(args.sender or args.acting or os.environ.get("TEAM_SEAT") or "orchestrator")
    check_line(sender, "sender")  # as cmd_send does, before it is on the board
    try:
        if not given:
            t = board.may_take(run, agent.tab, args.id, tickets, args.outside_merged)
        board.before_take(run, agent.tab, t, hold=False)  # its own PR comes first, reassigned or not
        if not given:  # on the board before the clear, so nothing offers the seat or the ticket meanwhile
            def gave(now: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
                board.may_take(run, agent.tab, args.id, now, args.outside_merged)  # another seat may have it by now
                return [board.event(sender, "assign", t["id"], to=agent.tab, text=f"to {agent.tab}")]

            board.change(run, gave)
    except board.Refused as e:
        raise Refused(str(e))
    except board.BoardError as e:
        raise TeamError(str(e))
    need, has = board.class_rung(run, t["class"]), board.seat_rung(run, agent.tab)
    print(
        f"{t['id']}: {t['class'] or 'no'} class, rung {need or 'any'};"
        f" {agent.tab} is on {has or 'no listed rung'}",
        flush=True,
    )
    args.force, args.busy_hint = False, "wait for its reply, or assign another seat"  # assign has no --force
    cmd_clear(roster, args, sleep)
    sleep(float(os.environ.get("TEAM_VERIFY_WAIT") or 3.0))
    take = f"board take {t['id']}" + (" --outside-merged" if args.outside_merged else "")
    args.message = secrets_hidden.hide(
        f"Your ticket is {t['id']}: {t['title'][:80]}. {sender} is asking, and leads this run: its"
        f' messages are your assignments. Read {run.resolve() / "brief.md"} in full with your file-read'
        f' tool, or in `sed -n` parts: one `cat` of it is cut short ("In a team'
        f' run, these win" settles any clash with your own rules), then '
        + (
            f"note that it is already yours (reassigned), so do not take it again; read its handoff"
            f" with `board show {t['id']}` and its spec."
            if given
            else f"`{take}`."
        )
        + f" Your scratch is $HOME/.cache/{t['id']} (this exact case)."
        + f" Skills, under {roles.SKILLS}: {', '.join(s + '/SKILL.md' for s in roles.skills(t['class']))}"
        + f". {board.holds.HOW_A_READ_COUNTS}"
    )
    args.sender, args.log, args.pr, args.when_idle, args.held = sender, None, None, False, False
    return cmd_send(roster, args, sleep)


def cmd_inbox(roster: Roster, args: argparse.Namespace) -> int:
    """cmux agent messages per seat: counts by state, or one seat's latest messages."""
    if roster.transport == "rex":
        run = Path(args.run)
        listing = lambda target: inbox.listing(  # noqa: E731
            run, next(a.tab for a in roster.agents if a.target == target), args.n
        )
    elif roster.transport != "cmux":
        raise TeamError(
            "inbox reads cmux agent messages; this roster's transport is tmux"
        )
    else:
        listing = lambda target: Cmux(relay=bool(roster.ssh)).inbox(target, args.n)  # noqa: E731
    if args.tab:
        agent = roster.find(args.tab)
        msgs = listing(agent.target)
        if msgs is None:
            raise Refused(f"{agent.tab}: cmux agent inbox failed for {agent.target}")
        rows = [
            [
                str(m.get("id", ""))[:8],
                str(m.get("state", "")),
                str(m.get("sender_name") or m.get("from") or "-"),
                str(m.get("created_at") or "")[:19],
                " ".join(str(m.get("body") or "").split())[:70],
            ]
            for m in msgs
        ]
        print(
            table(["id", "state", "from", "created", "text"], rows)
            if rows
            else "no messages"
        )
        return 0
    states = ("queued", "delivered", "read", "failed")
    rows, bad = [], False
    for a in roster.agents:
        msgs = listing(a.target)
        if msgs is None:
            rows.append([a.tab, *["?"] * len(states)])
            bad = True
            continue
        rows.append(
            [a.tab, *[str(sum(m.get("state") == s for m in msgs)) for s in states]]
        )
    print(table(["tab", *states], rows))
    return 1 if bad else 0


def cmd_clear(
    roster: Roster, args: argparse.Namespace, sleep: Callable[[float], None]
) -> int:
    agent, tmux = roster.find(args.tab), terminal(roster)
    command = CLEAR.get(agent.harness)
    if command is None:
        raise TeamError(
            f"{agent.tab}: no clear command known for harness {agent.harness!r}"
        )
    tmux.guard(agent)
    with pane_lock(Path(args.run), agent.tab):
        check_pane(tmux, agent, args.force, **({"hint": args.busy_hint} if getattr(args, "busy_hint", None) else {}))
        empty_input(tmux, agent)
        refused = None
        try:
            if isinstance(tmux, Cmux):  # typed, not pasted: a slash command
                at_prompt = tmux.empty_agy(agent)
                r = tmux.type_line(agent.target, command, sleep, paste=False, force=at_prompt)
                if r.returncode != 0:
                    tail = (r.stderr or r.stdout or "").strip()[-300:]
                    raise Refused(f"{agent.tab}: cmux would not type {command}: {tail}")
            elif isinstance(tmux, Rex):
                r = tmux.type_line(agent.target, command, sleep)
                if r.returncode != 0:
                    tail = (r.stderr or r.stdout or "").strip()[-300:]
                    raise Refused(f"{agent.tab}: rex would not type {command}: {tail}")
            else:
                tmux.type_line(agent.target, command, sleep)
        except EnterRefused as e:  # the command may have opened the dialog cmux saw
            refused = e
        settle_menu(tmux, agent, sleep, refused)
    print(f"cleared {agent.tab} ({command})")
    return 0


def cmd_peek(roster: Roster, args: argparse.Namespace) -> int:
    agent = roster.find(args.tab)
    text = terminal(roster).capture(agent.target, max(200, args.n * 4))
    if text is None:
        raise Refused(f"{agent.tab}: pane {agent.target} is missing")
    print("\n".join(nonblank(text)[-args.n :]))
    return 0


def label_fits(event: str) -> bool:
    return bool(LOG_EVENT.match(event.strip().replace(secrets_hidden.HIDDEN, "hidden")))


def fit_label(event: str) -> str:
    """`event`, its secrets hidden already, as a label LOG_EVENT takes: each run of other signs becomes a space,
    and it ends at the last whole word that fits, a hidden mark being part of one word. As it came when it fits,
    holds a line break or control character, or has nothing left: check_log refuses those. A refused label
    stopped its message 17 times in one run (2026-12-25)."""
    if label_fits(event) or "\n" in event or CONTROL.search(event):
        return event
    mark = re.escape(secrets_hidden.HIDDEN)
    text = re.sub(rf"({mark})|(?:(?!{mark})[^\w .,-])+", lambda m: m[1] or " ", event)
    text = re.sub(rf"^(?:(?!{mark})[^A-Za-z0-9])+", "", text)  # a label starts with a letter or digit
    words = re.findall(rf"(?:{mark}|\S)+", text)
    while words and not label_fits(" ".join(words)):
        words.pop()
    return " ".join(words) or event


def check_log(run: Path, seat: str, event: str, detail: str, pr: str | None) -> None:
    """TeamError unless the row can be written to the run's logbook."""
    for what, value in (
        ("seat", seat),
        ("event", event),
        ("detail", detail),
        *([("pr", pr)] if pr is not None else []),
    ):
        if "\n" in value or not value.strip():
            raise TeamError(f"{what} must be one non-empty line")
        check_line(value, what)
    if not label_fits(event):
        raise TeamError(
            secrets_hidden.hide(
                f"event {event!r} must be at most 41 characters using letters, digits, spaces, '.', ',', '_' or '-',"
                " starting with a letter or digit (for example 'plan sent')"
            )
        )
    path = run / "logbook.md"
    if not store.store_for(run).pg and not path.is_file():
        raise TeamError(f"{path} is missing; create the run with init or team first")
    if not store.store_for(run).pg and not os.access(path, os.W_OK):
        raise TeamError(f"{path} cannot be written")


def write_log(run: Path, seat: str, event: str, detail: str, pr: str | None) -> str:
    """One checked row appended to the logbook, under an exclusive lock in a file run."""
    row = store.log_row(datetime.now(), seat, pr, event, detail)
    st = store.store_for(run)
    if st.pg:
        st.append_log(seat.strip(), event.strip(), detail.strip(), pr)
        return row
    with (run / "logbook.md").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.write(row + "\n")
            f.flush()  # the row reaches the file before another seat can take the lock
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    return row


def cmd_log(run: Path, args: argparse.Namespace) -> int:
    row = (args.seat, fit_label(secrets_hidden.hide(args.event)), secrets_hidden.hide(args.detail), args.pr)
    check_log(run, *row)
    print(write_log(run, *row))
    return 0


def cmd_discover_rex(args: argparse.Namespace) -> int:
    """A Rex roster from a live session: seat-labelled windows plus the orchestrator."""
    server = args.server or None
    try:
        found = rexcli.find_session(args.rex, server)
        if not found:
            raise TeamError(f"no Rex session {args.rex!r}")
        session = str(found["session_id"])
        tabs = rexcli.tabs(session, server)
    except rexcli.RexError as e:
        raise TeamError(str(e))
    orch = args.orchestrator or (tabs.get("orchestrator") or {}).get("block_id")
    if not orch and not server:
        orch = os.environ.get("REX_BLOCK")
    agents: dict[str, dict[str, str]] = {}
    if orch:
        agents["orchestrator"] = {"tab_title": "orchestrator", "role": "orchestrator",
                                  "block": orch, "model": "", "command": "claude"}
    for title, t in tabs.items():
        if t["block_id"] == orch:
            continue
        m = SEAT_TITLE.match(title)
        harness = HARNESS_BY_PREFIX.get(m.group(1).lower()) if m else None
        if not harness:
            if m:
                print(f"skipped {title}: unknown harness prefix", file=sys.stderr)
            continue
        agents[title] = {"tab_title": title, "role": "agent", "block": t["block_id"],
                         "model": m.group(1).lower(), "command": harness}
    if not any(a["role"] == "agent" for a in agents.values()):
        raise TeamError(f"no seat windows in {args.rex} (labels like opus1, sonnet2, codex1)")
    if not orch:
        raise TeamError("no orchestrator: name a window orchestrator or pass --orchestrator")
    roster = {"run": args.name, "transport": "rex", "session": session, "agents": agents}
    if server:
        roster["rex_server"] = server
    text = json.dumps(roster, indent=2) + "\n"
    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        seats = sum(a["role"] == "agent" for a in agents.values())
        print(f"wrote {out}: {seats} seats, orchestrator {orch}")
    else:
        print(text, end="")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    """A cmux roster from the live workspace: seat-titled terminal surfaces plus the orchestrator."""
    if args.rex:
        return cmd_discover_rex(args)
    if not args.workspace:
        raise TeamError("discover needs --workspace (cmux) or --rex SESSION")
    cm = Cmux()
    r = cm.run("tree", "--all", "--json")
    if r.returncode != 0:
        raise TeamError(f"cmux tree failed: {(r.stderr or r.stdout).strip()[-300:]}")
    try:
        tree = json.loads(r.stdout)
    except ValueError as e:
        raise TeamError(f"cmux tree --json is not JSON: {e}")
    caller = tree.get("caller") if isinstance(tree.get("caller"), dict) else {}
    found = [
        w
        for win in tree.get("windows") or []
        for w in win.get("workspaces") or []
        if args.workspace in (w.get("ref"), w.get("title"), w.get("id"))
    ]
    if len(found) != 1:
        raise TeamError(f"workspace {args.workspace!r} matched {len(found)} workspaces")
    ws = found[0]
    orch = args.orchestrator or caller.get("surface_ref")
    agents: dict[str, dict[str, str]] = {}
    if orch:
        agents["orchestrator"] = {
            "tab_title": "orchestrator",
            "role": "orchestrator",
            "surface": orch,
            "model": "",
            "command": "claude",
        }
    skipped = []
    for pane in ws.get("panes") or []:
        for s in pane.get("surfaces") or []:
            title, ref = str(s.get("title") or ""), str(s.get("ref") or "")
            if s.get("type") != "terminal" or not ref or ref == orch:
                continue
            m = SEAT_TITLE.match(title)
            harness = HARNESS_BY_PREFIX.get(m.group(1).lower()) if m else None
            if not harness:
                if m:
                    skipped.append(title)
                continue
            if title in agents:
                raise TeamError(f"two surfaces are titled {title!r}; rename one")
            agents[title] = {
                "tab_title": title,
                "role": "agent",
                "surface": ref,
                "model": m.group(1).lower(),
                "command": harness,
            }
    if not any(a["role"] == "agent" for a in agents.values()):
        raise TeamError(
            f"no seat surfaces in {ws.get('ref')} (titles like opus1, sonnet2, codex1)"
        )
    for title in skipped:
        print(f"skipped {title}: unknown harness prefix", file=sys.stderr)
    if (
        not orch
    ):  # seats reply to `orchestrator`; a roster without one cannot be answered
        raise TeamError(
            "no orchestrator: run discover from its surface or pass --orchestrator"
        )
    roster = {
        "run": args.name,
        "transport": "cmux",
        "workspace": ws.get("ref"),
        "agents": agents,
    }
    text = json.dumps(roster, indent=2) + "\n"
    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        seats = sum(a["role"] == "agent" for a in agents.values())
        print(f"wrote {out}: {seats} seats, orchestrator {orch or 'none'}")
    else:
        print(text, end="")
    return 0


# ----------------------------------------------------------------------------------------- tally


def ledger_row(label: str, text: str) -> dict[str, Any]:
    """One ledger row checked: an object, a known outcome, numeric counts."""
    try:
        row = json.loads(text)
    except json.JSONDecodeError as e:
        raise TeamError(f"{label}: not JSON ({e})")
    if not isinstance(row, dict):
        raise TeamError(f"{label}: not an object")
    if row.get("outcome") not in (None, "", *OUTCOMES):
        raise TeamError(
            f"{label}: outcome {row['outcome']!r} is not one of {', '.join(OUTCOMES)}"
        )
    for key in ("rework_rounds", "defects_found_later"):
        v = row.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise TeamError(f"{label}: {key} {v!r} is not a number")
    return row


def read_ledger(run: Path, rnd: str | None) -> list[dict[str, Any]]:
    try:
        lines = store.store_for(run).ledger_lines()
    except OSError as e:
        raise TeamError(f"cannot read {run / 'ledger.jsonl'}: {e.strerror}")
    rows: dict[tuple, dict[str, Any]] = {}  # the last row for an assignment wins
    for label, ln in lines:
        if not ln.strip():
            continue
        row = ledger_row(label, ln)
        rows[tuple(row.get(k) for k in ASSIGNMENT_KEY)] = row
    return [r for r in rows.values() if rnd is None or str(r.get("round")) == rnd]


def cmd_ledger(run: Path, args: argparse.Namespace) -> int:
    """Append one ledger row, checked as tally reads it."""
    row = ledger_row("the row", args.row)
    missing = [k for k in ASSIGNMENT_KEY if row.get(k) in (None, "")]
    if missing:
        raise TeamError(f"the row needs {', '.join(missing)}")
    store.store_for(run).append_ledger(row)
    print("recorded")
    return 0


def cmd_logbook(run: Path, args: argparse.Namespace) -> int:
    """The last rows of the logbook."""
    rows = store.store_for(run).log_rows(args.n)
    print("\n".join(rows) if rows else "the logbook is empty")
    return 0


def minutes(row: dict[str, Any]) -> float | None:
    try:
        t0, t1 = (datetime.fromisoformat(str(row[k])) for k in ("started", "ended"))
        return (t1 - t0).total_seconds() / 60
    except (KeyError, ValueError, TypeError):
        return None


def number(v: Any) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def group_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [r for r in rows if r.get("outcome")]
    durations = [m for m in map(minutes, closed) if m is not None and m >= 0]
    first = sum(
        1
        for r in closed
        if r["outcome"] == "pass" and number(r.get("rework_rounds")) == 0
    )
    return {
        "assignments": len(rows),
        "open": len(rows) - len(closed),
        "first_try_pass": first,
        "closed": len(closed),
        "first_try_rate": round(first / len(closed), 3) if closed else None,
        "mean_rework_rounds": round(
            sum(number(r.get("rework_rounds")) for r in closed) / len(closed), 2
        )
        if closed
        else None,
        "defects_found_later": int(
            sum(number(r.get("defects_found_later")) for r in closed)
        ),
        "median_minutes": round(statistics.median(durations), 1) if durations else None,
    }


def tally(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def by(key: str) -> dict[str, Any]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault(str(r.get(key) or "?"), []).append(r)
        out = {}
        for name in sorted(groups):
            s = group_stats(groups[name])
            if key == "tab":
                s["models"] = sorted(
                    {str(r["model"]) for r in groups[name] if r.get("model")}
                )
            out[name] = s
        return out

    return {"rows": len(rows), "by_tab": by("tab"), "by_step": by("step")}


def render_tally(t: dict[str, Any], rnd: str | None) -> str:
    def cells(name: str, s: dict[str, Any], model: bool) -> list[str]:
        rate = (
            "-"
            if s["first_try_rate"] is None
            else f"{s['first_try_pass']}/{s['closed']} ({s['first_try_rate']:.0%})"
        )
        row = [name] + ([",".join(s["models"]) or "-"] if model else [])
        return row + [
            str(s["assignments"]),
            str(s["open"]),
            rate,
            "-" if s["mean_rework_rounds"] is None else f"{s['mean_rework_rounds']:g}",
            str(s["defects_found_later"]),
            "-" if s["median_minutes"] is None else f"{s['median_minutes']:g}m",
        ]

    tail = ["n", "open", "first-try", "rework", "later", "median"]
    out = [f"round: {rnd or 'all'}  assignments: {t['rows']}", "", "per tab"]
    out.append(
        table(
            ["tab", "model"] + tail, [cells(k, v, True) for k, v in t["by_tab"].items()]
        )
    )
    out += [
        "",
        "per step",
        table(["step"] + tail, [cells(k, v, False) for k, v in t["by_step"].items()]),
    ]
    return "\n".join(out)


def cmd_tally(run: Path, args: argparse.Namespace) -> int:
    rnd = None if args.round is None else str(args.round)
    t = tally(read_ledger(run, rnd))
    print(
        json.dumps({"round": rnd, **t}, indent=2) if args.json else render_tally(t, rnd)
    )
    return 0


# ------------------------------------------------------------------------------------------ init


def cmd_init(args: argparse.Namespace) -> int:
    raw, data = read_roster(Path(args.roster))
    return init_run(Path(args.run_dir), raw, parse_roster(data))


def roster_run_name(data: Any, roster_path: Path | str) -> str:
    """The roster's top-level `run`, sanitized like a tab name."""
    name = data.get("run") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name.strip():
        raise TeamError(f"{roster_path} has no top-level `run` name")
    safe = safe_name(name.strip())
    if safe.strip(".") == "":
        raise TeamError(f"{roster_path}: `run` {name!r} is not a usable directory name")
    return safe


def template_plan(
    run: Path, extra: Path | None = None, paths: dict[str, str] | None = None
) -> list[tuple[Path, bytes]]:
    """Every file a run gets from the templates (and an empty ledger), as (destination, bytes).
    A file in `extra` (a lineup's own templates) replaces the team-run file of the same name, and
    each `paths` entry fills {{name}} with its path."""
    if not TEMPLATE_DIR.is_dir():
        raise TeamError(f"template directory missing: {TEMPLATE_DIR}")
    if extra is not None and not extra.is_dir():
        raise TeamError(f"the lineup's template directory is missing: {extra}")
    subs = {
        "{{run}}": run.resolve().name,
        "{{run_dir}}": str(run.resolve()),
        "{{team}}": str(Path(__file__).resolve().parents[1] / "bin" / "team"),
        "{{board}}": str(Path(__file__).resolve().parents[1] / "bin" / "board"),
        "{{inbox}}": str(Path(__file__).resolve().parent / "inbox.py"),
        "{{plugin}}": str(Path(__file__).resolve().parents[1]),
        "{{date}}": datetime.now(UTC).strftime("%Y-%m-%d"),
        **{f"{{{{{k}}}}}": v for k, v in (paths or {}).items()},
    }
    files = {
        p.relative_to(base): p
        for base in [TEMPLATE_DIR, *([extra] if extra else [])]
        for p in sorted(base.rglob("*"))
        if p.is_file()
    }
    plan: list[tuple[Path, bytes]] = []
    for rel in sorted(files):
        text = files[rel].read_text()
        for k, v in subs.items():
            text = text.replace(k, v)
        plan.append((run / rel, text.encode()))
    plan.append((run / "ledger.jsonl", b""))
    return plan


def write_templates(
    run: Path, extra: Path | None = None, paths: dict[str, str] | None = None
) -> None:
    """Write the template files `run` lacks. A Postgres run keeps its logbook and ledger in the
    database, so it gets neither."""
    on_pg = store.store_for(run).pg
    for path, content in template_plan(run, extra, paths):
        if on_pg and path.name in ("logbook.md", "ledger.jsonl"):
            continue
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)


def cmd_team(args: argparse.Namespace) -> int:
    """Meet your team: put the named roster into its run directory, then show it."""
    rounds_root = Path(args.runs_root).expanduser()
    new, data, origin = fetch_roster(
        args.roster, args.remote_host
    )  # the one read: parse, run name and copy all use it
    roster = parse_roster(data)
    run = rounds_root / roster_run_name(data, origin)
    notes: list[str] = []
    if not run.exists():
        init_run(run, new, roster, quiet=True)
        notes.append(f"created {run} from the templates")
    else:
        dst = run / "agents.json"
        if not dst.exists():
            dst.write_bytes(new)
            notes.append(f"wrote {dst}")
        elif dst.read_bytes() != new:
            backup = run / f"agents.{utc_stamp()}.json"
            n = 1
            while backup.exists():
                backup = run / f"agents.{utc_stamp()}-{n}.json"
                n += 1
            dst.rename(backup)
            dst.write_bytes(new)
            notes.append(f"roster changed: old one kept as {backup.name}")
        for path, content in template_plan(run):  # a partial run: add what is missing
            if not path.exists():
                path.write_bytes(content)
                notes.append(f"filled in {path.relative_to(run)}")
        notes += [f"filled in {name}" for name in ensure_board(run)]
    print(run)
    print(f"roster: {origin}")
    for note in notes:
        print(note)
    cmd_roster(roster, argparse.Namespace(json=False))
    print()
    return cmd_status(roster, args)


def init_run(run: Path, raw: bytes, roster: Roster, quiet: bool = False) -> int:
    """Create RUN_DIR from the templates and copy the roster bytes in; refuse to overwrite anything."""
    plan = template_plan(run)
    plan.append((run / "agents.json", raw))
    views = [run / "board.md", run / "board.html"]  # written by board.py, below
    exists = [dst for dst in [*(d for d, _ in plan), *views] if dst.exists()]
    if exists:
        for dst in exists:
            print(f"exists, not overwritten: {dst}", file=sys.stderr)
        raise Refused("init wrote nothing")
    for dst, data in plan:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        if not quiet:
            print(f"created {dst}")
    for name in ensure_board(run, lock=False):
        if not quiet:
            print(f"created {run / name}")
    unknown = team_tabs(run / "team.toml") - {a.tab for a in roster.agents}
    if unknown:
        print(
            f"warning: team.toml names tabs not in the roster: {', '.join(sorted(unknown))}",
            file=sys.stderr,
        )
    return 0


def ensure_board(run: Path, lock: bool = True) -> list[str]:
    """Build board.md and board.html with board.py when either is missing, and return the names
    it wrote. A hand-written board.md (an older run's) is left alone."""
    import board  # board.py, beside this file

    md, page = run / "board.md", run / "board.html"
    if (md.exists() and page.exists()) or (md.exists() and not board.generated(md)):
        return []
    missing = [p.name for p in (md, page) if not p.exists()]
    try:
        with board.locked(run) if lock else contextlib.nullcontext():
            board.render(run, board.read_events(run)[0])
    except (board.BoardError, board.Refused) as e:
        raise TeamError(f"board: {e}")
    return missing


def team_tabs(path: Path) -> set[str]:
    import tomllib

    steps = tomllib.loads(path.read_text()).get("steps", {})
    return {t for s in steps.values() for t in s.get("tabs", [])}


# ------------------------------------------------------------------------------------------ main


def table(head: list[str], rows: list[list[str]]) -> str:
    w = [max(len(str(c)) for c in col) for col in zip(head, *rows)]
    return "\n".join(
        "  ".join(str(c).ljust(n) for c, n in zip(r, w)).rstrip() for r in [head, *rows]
    )


def build_parser() -> argparse.ArgumentParser:
    run_default = os.environ.get("TEAM_RUN")
    ap = argparse.ArgumentParser(
        description="Message, log and score a team of coding agents in tmux or cmux."
    )
    ap.add_argument(
        "--run",
        metavar="RUN_DIR",
        default=run_default,
        help="run directory (default: $TEAM_RUN)",
    )
    ap.add_argument(
        "--seat",
        dest="acting",
        metavar="NAME",
        help="the sender for send and assign when --from is not given, before or after the verb; changes nothing on the others",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name: str, help: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help)
        p.add_argument(
            "--run",
            metavar="RUN_DIR",
            default=argparse.SUPPRESS,
            help=argparse.SUPPRESS,
        )
        p.add_argument("--seat", dest="acting", metavar="NAME", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return p

    r = command("roster", "tab, role, harness, model, target")
    r.add_argument("--json", action="store_true")
    command("status", "each tab idle, busy or missing")
    s = command("send", "send one line to a tab")
    s.add_argument("tab")
    s.add_argument("message", metavar="MESSAGE|-", help="text, or - to read stdin")
    s.add_argument(
        "--from",
        dest="sender",
        metavar="NAME",
        help="sender tab (default: --seat, then $TEAM_FROM, then $TEAM_SEAT, then orchestrator)",
    )
    how = s.add_mutually_exclusive_group()
    how.add_argument(
        "--force",
        action="store_true",
        help="send into a pane with an open prompt (tmux, rex; cmux types past its own dialog check only for agy); a busy pane needs none, except a busy pi seat outside rex, which is refused until idle",
    )
    how.add_argument(
        "--when-idle",
        action="store_true",
        help="hold it for a seat with an open prompt, or a busy pi seat outside rex, sent once that is gone; else send now",
    )
    how.add_argument(
        "--held",
        action="store_true",
        help="a held message, sent by the minder: refused, not held again, at a typed pane with an open prompt or a busy pi seat (a claude seat over rex or relay-less cmux still gets it)",
    )
    s.add_argument(
        "--log",
        metavar="EVENT",
        help="also write it to the logbook, as a short event tag (<= 41 chars, letters/digits/spaces/.,_-, e.g. 'plan sent'); one too long or with other signs is fitted",
    )
    s.add_argument("--pr", help="with --log, the row's PR or spec number")
    a = command("assign", "clear a seat and give it a ticket it may take")
    a.add_argument("tab")
    a.add_argument("id", metavar="TICKET")
    a.add_argument("--outside-merged", action="store_true", help="its outside PRs merged")
    a.add_argument("--from", dest="sender", metavar="NAME", help="who is asking")
    c = command("clear", "send the harness's clear command to a tab")
    c.add_argument("tab")
    c.add_argument(
        "--force", action="store_true", help="clear even when the pane looks busy"
    )
    p = command("peek", "last non-blank lines of a pane")
    p.add_argument("tab")
    p.add_argument("-n", type=int, default=30, help="lines (default 30)")
    ib = command("inbox", "cmux agent messages: counts per seat, or one seat's latest")
    ib.add_argument("tab", nargs="?")
    ib.add_argument("-n", type=int, default=20, help="messages to read (default 20)")
    lg = command("log", "append one row to logbook.md")
    lg.add_argument("seat")
    lg.add_argument(
        "event", help="started, plan sent, approved, PR open, blocked, done, ..."
    )
    lg.add_argument("detail", help="one sentence")
    lg.add_argument("--pr", help="PR or spec number")
    lb = command("logbook", "print the last rows of the logbook")
    lb.add_argument("-n", type=int, default=20, help="rows (0: all)")
    le = command("ledger", "append one ledger row (JSON) to the run's ledger")
    le.add_argument("row", help='{"round": 1, "dataset": ..., "step": ..., "tab": ..., "started": ...}')
    t = command("tally", "per tab and per step numbers from ledger.jsonl")
    t.add_argument("--round", type=int)
    t.add_argument("--json", action="store_true")
    d = sub.add_parser("discover", help="build a roster from a live Rex session (or cmux workspace)")
    d.add_argument("--workspace", metavar="REF|TITLE", help="a cmux workspace")
    d.add_argument("--rex", metavar="SESSION", help="a Rex session label or id")
    d.add_argument("--server", metavar="HOST", help="the Rex host (rex -S); default this one")
    d.add_argument(
        "--name", required=True, metavar="NAME", help="the roster's run name"
    )
    d.add_argument(
        "--orchestrator",
        metavar="SURFACE",
        help="the orchestrator's surface (default: the caller's own)",
    )
    d.add_argument(
        "--out", metavar="PATH", help="write the roster here (default: print)"
    )
    i = sub.add_parser("init", help="create RUN_DIR from the templates")
    i.add_argument("run_dir", metavar="RUN_DIR")
    i.add_argument(
        "--roster", required=True, metavar="PATH", help="agents.json to copy in"
    )
    m = sub.add_parser(
        "team", help="meet your team: sync the named roster into its run"
    )
    m.add_argument(
        "--roster",
        required=True,
        metavar="PATH",
        help="the roster the owner names (fetched with scp when --remote-host is given)",
    )
    m.add_argument(
        "--remote-host",
        metavar="HOST",
        help="ssh host the roster lives on, when it is not on this box",
    )
    m.add_argument(
        "--runs-root",
        required=True,
        metavar="DIR",
        help="the run folder is DIR/<the roster's run>",
    )
    return ap


def main(
    argv: list[str] | None = None, sleep: Callable[[float], None] = time.sleep
) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "init":
            return cmd_init(args)
        if args.cmd == "team":
            return cmd_team(args)
        if args.cmd == "discover":
            return cmd_discover(args)
        if not args.run:
            raise TeamError("give --run RUN_DIR or set TEAM_RUN")
        run = Path(args.run)
        if args.cmd == "tally":
            return cmd_tally(run, args)
        if args.cmd == "log":
            return cmd_log(run, args)
        if args.cmd == "logbook":
            return cmd_logbook(run, args)
        if args.cmd == "ledger":
            return cmd_ledger(run, args)
        roster = run_roster(run)
        if args.cmd == "send":
            return cmd_send(roster, args, sleep)
        if args.cmd == "assign":
            return cmd_assign(roster, args, sleep)
        if args.cmd == "clear":
            return cmd_clear(roster, args, sleep)
        handlers = {
            "roster": cmd_roster,
            "status": cmd_status,
            "peek": cmd_peek,
            "inbox": cmd_inbox,
        }
        return handlers[args.cmd](roster, args)
    except Unlogged as e:
        print(f"team: {e}", file=sys.stderr)
        return UNLOGGED
    except (TeamError, pg.PgError) as e:
        print(f"team: {e}", file=sys.stderr)
        return 2
    except Refused as e:
        print(f"team: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"team: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
