#!/usr/bin/env python3
"""board_server: serve a run's live board over HTTP, drawn from its store on every request, and take
the person's comments on its tickets.
  board_server.py --run RUN_DIR --bind IP --port N

GET / is the board page (backlog, seats, report cards; it draws itself again every 10 s, and waits while
a comment is being written). For a Postgres run each ticket shows its comments and a box to add one.
GET /board.md is the same board as markdown, GET /run names the run, this server's pid and its
scripts' folder (so a starter can tell whether the port already serves this run), and POST /comment saves a comment.
GET /master is every lane's graded work (master_board.py), and POST /rate saves the person's own grade of some. Other
paths are 404.

Who may post. A server bound to a loopback address takes posts from this machine only; one bound to
a tailnet address takes posts from devices of the tailnet user who runs it (`tailscale whois` of the
peer against `tailscale status`; $BOARD_TAILSCALE, default `tailscale`). Every post must also come
from the board's own page. Its Host names this board, and may use a valid .localhost alias on a
loopback board's port. Its Origin is that same http://Host. That check runs before tailscale.
A body is at most MAX_BODY bytes (room for a full-length comment in any script, urlencoded), and
a connection that stalls for REQUEST_TIMEOUT_S is dropped.

A saved comment is sent as one line to the seat it concerns (the ticket's holder while taken, the
seat that put it back while in review, else the orchestrator) with `team.py send ... --from <the person's seat>`
($BOARD_TEAM_PY, default this folder's team.py). A failed send keeps the comment. The page asks for
NDJSON and stays where it is: it gets one line once the comment is saved, with the ticket's comments,
and one once the seat was told, or why not. A post without the page's script waits for both, and the
page comes back on the ticket, its comments open, with one line saying what happened. That line is
signed with a key this process makes at start, so a link from anywhere else cannot put words on
the page.

When a script in its folder changes, the server starts itself again on the new code, so the page
never shows an old board; new code that does not load is left until it changes again.

ensure() (used by the starters) makes sure one server for this run answers on the port: it leaves
one already serving this run from this folder, replaces any other board server, and refuses a port
that something else holds. The started server is detached and logs to RUN_DIR/locks/board-server.log.
"""

from __future__ import annotations

import argparse
import contextlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shlex
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import board
import human
import master_board
import pg
import store
import team

# bytes in one POST /comment, so a Content-Length cannot make the server read without end: a
# comment's characters are up to 4 UTF-8 bytes, each sent as %XX, and the ticket id and field
# names fit in the rest
MAX_BODY = board.COMMENT_MAX * 12 + 1024
DRAIN_MAX = 1 << 20  # a refused body up to this size is read first, so the reply is not reset away
NDJSON = "application/x-ndjson"
# seconds for one send: comments posted one after another wait for each other in the same seat's pane
SEND_TIMEOUT_S = team.LOCK_WAIT + 30
REQUEST_TIMEOUT_S = 30  # seconds a connection may sit idle or stall mid-request
START_WAIT_S = 5.0


class ServerError(Exception):
    pass


# ------------------------------------------------------------------------------- who may post


def loopback(addr: str) -> bool:
    if addr == "localhost":
        return True
    try:
        return ipaddress.ip_address(addr).is_loopback
    except ValueError:
        return False


def tailscale(*args: str) -> dict[str, Any]:
    """`tailscale COMMAND --json [ARGS]` parsed; raises ServerError naming tailscale when it cannot
    answer. --json goes before the peer: the CLI reads a flag after it as a second peer."""
    exe = shlex.split(os.environ.get("BOARD_TAILSCALE") or "tailscale")
    try:
        r = subprocess.run([*exe, args[0], "--json", *args[1:]], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ServerError(f"tailscale {args[0]} did not answer ({e})")
    if r.returncode:
        last = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]
        raise ServerError(f"tailscale {args[0]} failed: {last}")
    try:
        data = json.loads(r.stdout)
    except ValueError:
        raise ServerError(f"tailscale {args[0]} printed something that is not JSON")
    return data if isinstance(data, dict) else {}


def may_post(bind: str, peer: str) -> str | None:
    """None when `peer` may post to a board bound to `bind`, else the reason it may not."""
    if loopback(bind):
        return None if loopback(peer) else f"this board takes comments from this machine only, not {peer}"
    try:
        who = tailscale("whois", peer)
        mine = (tailscale("status").get("Self") or {}).get("UserID")
    except ServerError as e:
        return f"cannot tell who {peer} is: {e}"
    # a tagged node is owned by no person, and shares one user id with every tagged node
    if (who.get("Node") or {}).get("Tags"):
        return f"{peer} is a tagged tailnet node, not a person's"
    theirs = (who.get("UserProfile") or {}).get("ID")
    if not theirs or not mine:
        return f"cannot tell who {peer} is: tailscale named no user"
    if theirs != mine:
        return f"{peer} belongs to another tailnet user"
    return None


def board_hosts(bind: str) -> set[str]:
    """The names a browser may use for this board: its address, and localhost or its tailnet
    machine name (short and full)."""
    if loopback(bind):
        return {bind, "localhost"}
    hosts = {bind}
    try:
        name = str((tailscale("status").get("Self") or {}).get("DNSName") or "").rstrip(".")
    except ServerError:
        name = ""
    if name:
        hosts |= {name, name.split(".", 1)[0]}
    return hosts


def host_parts(host: str, port: int) -> tuple[str, str]:
    """A Host header as (name, port). A header with no port reaches this server only when its
    port is HTTP's default, 80 (browsers leave it off); otherwise it has no name here."""
    name, sep, given = host.rpartition(":")
    if sep:
        return name, given
    return (host, "80") if port == 80 else ("", "")


# RFC 6761 reserves .localhost and its subdomains for loopback.
LOCALHOST_ALIAS = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+localhost", re.ASCII | re.IGNORECASE)


def host_allowed(bind: str, name: str, given_port: str, port: int) -> bool:
    if name in board_hosts(bind):
        return True
    name = name.removesuffix(".")
    return (
        loopback(bind) and given_port == str(port) and len(name) <= 253
        and LOCALHOST_ALIAS.fullmatch(name) is not None
    )


# ------------------------------------------------------------------------------------ messages


def one_line(text: str) -> str:
    return " ".join(text.split())


def notify(run: Path, t: dict[str, Any], text: str, more: str = "") -> str:
    """Tell the seat the comment concerns, with `more` at the end; returns what happened, for the page's notice."""
    try:
        tab = board.recipient(t, board.roster(run))
    except (board.BoardError, pg.PgError, OSError) as e:  # the comment is already saved
        return f"nobody was messaged: cannot read the roster: {e}"
    message = (
        f"{human.title()} commented on {t['id']} ({one_line(t['title'])}): "
        f"{one_line(text)} · all of it: board.py comments {t['id']}{more}"
    )
    exe = shlex.split(os.environ.get("BOARD_TEAM_PY") or "") or [sys.executable, str(SCRIPTS / "team.py")]
    try:
        r = subprocess.run(
            [*exe, "--run", str(run), "send", tab, message, "--from", human.seat()],
            capture_output=True, text=True, timeout=SEND_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return f"{tab} was not messaged: no answer in {SEND_TIMEOUT_S} s"
    except OSError as e:
        return f"{tab} was not messaged: cannot run {exe[0]} ({e.strerror})"
    lines = [ln for ln in (r.stderr or r.stdout).splitlines() if ln.strip()]
    if r.returncode in (team.UNSEEN, team.UNLOGGED):  # it went: sending it again sends it twice
        return (lines or [f"sent to {tab}"])[-1].strip()
    if r.returncode:
        return f"{tab} was not messaged: {(lines or [f'exit {r.returncode}'])[-1].strip()}"
    if lines and lines[-1].startswith("held for"):  # a seat with an open prompt: the minder sends it once it is gone
        return lines[-1].strip()
    return f"sent to {tab}"


# ------------------------------------------------------------------------------------- handler


def handler(run: Path, bind: str) -> type[BaseHTTPRequestHandler]:
    key = secrets.token_bytes(16)  # signs this server's notices; a restart drops an unseen one

    def sign(text: str) -> str:
        return hmac.new(key, text.encode(), "sha256").hexdigest()[:20]

    class Board(BaseHTTPRequestHandler):
        timeout = REQUEST_TIMEOUT_S  # a request that stalls is dropped, not held forever
        def do_GET(self) -> None:
            # DNS rebinding: a page whose name was pointed at this address reads nothing
            host = self.headers.get("Host") or ""
            port = self.server.server_address[1]
            name, given = host_parts(host, port)
            if not host_allowed(bind, name, given, port):
                return self.reply(403, "text/plain", "refused: this board answers to its own name only\n")
            parts = urllib.parse.urlsplit(self.path)
            if parts.path == "/run":
                body = json.dumps({"run": str(run.resolve()), "pid": os.getpid(), "scripts": str(SCRIPTS)})
                return self.reply(200, "application/json", body + "\n")
            if parts.path not in ("/", "/index.html", "/board.md", "/master"):
                return self.reply(404, "text/plain", "not found\n")
            query = urllib.parse.parse_qs(parts.query)
            notice = (query.get("said") or [""])[0]
            # only a notice this server wrote after a post is shown: a link cannot put words here
            # bytes: compare_digest raises on a str that is not ASCII, and the sig is the URL's
            if not hmac.compare_digest(sign(notice).encode(), (query.get("sig") or [""])[0].encode()):
                notice = ""
            try:
                if parts.path == "/master":  # a file run's page has no button to it: `server` below is false
                    return self.reply(200, "text/html; charset=utf-8", master_board.page(run, notice))
                server = store.store_for(run).pg  # a file run cannot keep comments: no box
                md, page = board.views(run, board.read_events(run)[0], server=server, notice=notice)
            except (board.BoardError, pg.PgError, OSError) as e:
                return self.reply(500, "text/plain", f"board: {e}\n")
            if parts.path == "/board.md":
                return self.reply(200, "text/markdown; charset=utf-8", md)
            return self.reply(200, "text/html; charset=utf-8", page)

        def do_POST(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path not in ("/comment", "/rate"):
                return self.refuse(404, "not found")
            host = self.headers.get("Host") or ""
            origin = self.headers.get("Origin") or ""
            port = self.server.server_address[1]
            name, given = host_parts(host, port)
            # the checks that cost nothing first: a cross-site post runs no tailscale
            if (
                origin != f"http://{host}"
                or given != str(port)
                or not host_allowed(bind, name, given, port)
            ):
                return self.refuse(
                    403,
                    f"refused: comments are taken only from this board's own page "
                    f"(Origin {origin or 'none'}, Host {host or 'none'})",
                )
            why = may_post(bind, self.client_address[0])
            if why:
                return self.refuse(403, f"refused: {why}")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self.refuse(400, "a Content-Length that is not a number")
            if length < 0:
                return self.refuse(400, "a negative Content-Length")
            if length > MAX_BODY:
                return self.refuse(413, f"a comment post is at most {MAX_BODY} bytes")
            body = self.rfile.read(length).decode("utf-8", "replace")
            fields = urllib.parse.parse_qs(body, keep_blank_values=True)
            if path == "/rate":
                given = {k: (fields.get(k) or [""])[0] for k in master_board.FIELDS}
                try:
                    outcome = f"saved: {master_board.rate(run, human.seat(), given)}"
                except (board.BoardError, pg.PgError, OSError) as e:
                    outcome = f"not saved: {e}"
                return self.back("/master", outcome, master_board.landing(given))
            tid = (fields.get("id") or [""])[0]
            text = (fields.get("text") or [None])[0]
            stays = NDJSON in (self.headers.get("Accept") or "")  # the page's script, which reads line by line
            try:
                t = board.add_comment(run, human.seat(), tid, text)
            except (board.BoardError, pg.PgError, OSError) as e:
                outcome = f"not saved on {tid}: {e}"
                if stays:
                    return self.reply(200, NDJSON, json.dumps({"saved": False, "said": outcome}) + "\n")
            else:
                if stays:
                    return self.saved(t, text or "")
                outcome = f"comment saved on {tid}, {notify(run, t, text or '')}"
            self.back("/", outcome, f"t-{tid}")

        def back(self, page: str, outcome: str, at: str) -> None:
            """Send the browser back to `page`, at the element `at`, with what happened as its notice."""
            where = f"{page}?said={urllib.parse.quote(outcome)}&sig={sign(outcome)}#{urllib.parse.quote(at)}"  # no line break gets through
            self.send_response(303)
            self.send_header("Location", where)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def saved(self, t: dict[str, Any], text: str) -> None:
            """Answer the page once the comment is saved, and again once its seat is told."""
            try:
                now = board.html_said(board.pg_store(run).comments(t["id"]))
            except (board.BoardError, pg.PgError, OSError):  # saved all the same: the page's next copy has it
                now = ""
            said = f"comment saved on {t['id']}"
            self.close_connection = True  # the answer has no length: it ends with the connection
            with contextlib.suppress(OSError):  # a page closed meanwhile: its seat is told all the same
                self.send_response(200)
                self.send_header("Content-Type", NDJSON)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(json.dumps({"saved": True, "said": said, "comments": now}).encode() + b"\n")
            told = notify(run, t, text)
            with contextlib.suppress(OSError):
                self.wfile.write(json.dumps({"said": f"{said}, {told}"}).encode() + b"\n")

        def refuse(self, code: int, text: str) -> None:
            try:  # read what was sent first: closing on unread bytes resets the reply away
                left = min(int(self.headers.get("Content-Length") or 0), DRAIN_MAX)
            except ValueError:
                left = 0
            while left > 0:
                got = self.rfile.read(min(left, 65536))
                if not got:
                    break
                left -= len(got)
            self.close_connection = True
            self.reply(code, "text/plain; charset=utf-8", text + "\n")

        def reply(self, code: int, kind: str, text: str) -> None:
            body = text.encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:  # one line per reload would bury the log
            pass

        def log_error(self, fmt: str, *args: object) -> None:
            print(f"board_server: {fmt % args}", file=sys.stderr, flush=True)

    return Board


def code() -> dict[str, int]:
    """When each script here last changed."""
    found = {}
    for p in SCRIPTS.glob("*.py"):
        try:
            found[p.name] = p.stat().st_mtime_ns
        except FileNotFoundError:  # being replaced right now
            found[p.name] = 0
    return found


class Server(ThreadingHTTPServer):
    """The board's server, which starts itself again when its code changes."""

    loaded = code()

    def service_actions(self) -> None:  # serve_forever calls it between requests
        found = code()
        if found == self.loaded:
            return
        self.loaded = found  # tried once per change
        new = [sys.executable, "-c", "import board_server"]
        if subprocess.run(new, cwd=SCRIPTS, capture_output=True).returncode == 0:
            os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])


# -------------------------------------------------------------------------------------- ensure


def probe(url: str) -> dict[str, Any] | None:
    """GET /run: its JSON, None when nothing listens; ServerError when something else answers."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
    try:
        with opener.open(url + "run", timeout=1) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError:
        data = None
    except urllib.error.URLError as e:
        if isinstance(e.reason, ConnectionRefusedError):
            return None
        data = None
    except (OSError, ValueError):
        data = None
    got = data if isinstance(data, dict) else {}
    pid = got.get("pid")
    # ensure() signals this pid: 0, -1 or 1 would reach this process group, every process of
    # this user, or init, and a bool is an int in Python
    if isinstance(got.get("run"), str) and type(pid) is int and pid > 1:
        return got
    raise ServerError("taken")


def check_port(bind: str, port: int) -> dict[str, Any] | None:
    """What answers on bind:port: nothing (None) or a board server ({run, pid}). Raises the
    ServerError ensure would when another program holds the port, so up can stop before it
    makes anything."""
    try:
        return probe(f"http://{bind}:{port}/")
    except ServerError:
        raise ServerError(f"port {port} is taken by another program; set board_port in the lineup")


def ensure(run: Path, bind: str, port: int) -> str:
    """One board server for `run` on bind:port, started detached if needed; returns its URL."""
    url = f"http://{bind}:{port}/"
    found = check_port(bind, port)
    mine = lambda got: got["run"] == str(run.resolve()) and got.get("scripts") == str(SCRIPTS)
    if found and mine(found):
        return url
    if found:  # another run's board, or an older plugin's: this one takes the port
        try:
            os.kill(found["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + START_WAIT_S
        while True:
            try:
                os.waitpid(found["pid"], os.WNOHANG)  # reap it when it was started from here
            except ChildProcessError:
                pass
            try:
                if probe(url) is None:
                    break
            except ServerError:
                pass
            if time.monotonic() > deadline:
                raise ServerError(f"the board server for {found['run']} (pid {found['pid']}) did not stop")
            time.sleep(0.1)
    log = run / "locks" / "board-server.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as out:
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--run", str(run),
             "--bind", bind, "--port", str(port)],
            stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True,
        )
    deadline = time.monotonic() + START_WAIT_S
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            found = probe(url)
        except ServerError:
            found = None
        if found and mine(found):
            return url
        time.sleep(0.1)
    tail = [ln for ln in log.read_text().splitlines() if ln.strip()][-1:] or ["(nothing logged)"]
    raise ServerError(f"the board server did not start on {url}; {log}: {tail[0]}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="board_server.py")
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--bind", required=True)
    p.add_argument("--port", required=True, type=int)
    args = p.parse_args(argv)
    if not args.run.is_dir():
        print(f"board_server: run folder {args.run} is missing", file=sys.stderr)
        return 2
    server = Server((args.bind, args.port), handler(args.run, args.bind))
    print(f"board for {args.run.name} on http://{args.bind}:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
