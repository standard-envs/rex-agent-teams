"""board_server.py: the user's comments are saved and the seat they concern is told; only this
machine (or the user's own tailnet devices) may post, from the board's own page; one server per port."""

from __future__ import annotations

import json
import os
import signal
import socket
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import board
import board_server
import pg
import store

ROSTER = {
    "run": "prun",
    "transport": "rex",
    "session": "session:0000-1",
    "agents": {
        "orchestrator": {"tab_title": "orchestrator", "role": "orchestrator", "block": "block:0000-1"},
        "agent3": {"tab_title": "agent3", "block": "block:0000-2"},
    },
}  # fmt: skip

FAKE_SEND = r"""#!{python}
import json, os, sys
with open(os.environ["FAKE_SEND_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("FAKE_SEND_EXIT", "0") != "0":
    print("agent3: the pane is busy", file=sys.stderr)
if os.environ.get("FAKE_SEND_OUT"):
    print(os.environ["FAKE_SEND_OUT"])
sys.exit(int(os.environ.get("FAKE_SEND_EXIT", "0")))
"""

FAKE_TAILSCALE = r"""#!{python}
import json, os, sys
if os.environ.get("FAKE_TS_LOG"):
    with open(os.environ["FAKE_TS_LOG"], "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("FAKE_TS_EXIT", "0") != "0":
    print("failed to connect to local tailscaled", file=sys.stderr)
    sys.exit(1)
# like the real CLI's flag parsing: a flag after the peer is a second peer
rest = sys.argv[2:]
peers = [i for i, a in enumerate(rest) if not a.startswith("-")]
if peers and any(a.startswith("-") for a in rest[peers[0]:]):
    print("too many arguments, expected at most one peer", file=sys.stderr)
    sys.exit(1)
if sys.argv[1] == "whois":
    tags = [t for t in os.environ.get("FAKE_PEER_TAGS", "").split(",") if t]
    print(json.dumps({"UserProfile": {"ID": int(os.environ["FAKE_PEER_USER"])},
                      "Node": {"Tags": tags}}))
else:
    print(json.dumps({"Self": {"UserID": int(os.environ["FAKE_SELF_USER"]),
                               "DNSName": "server.tail1234.ts.net."}}))
"""


def script(path: Path, text: str) -> Path:
    path.write_text(text.replace("{python}", sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def prun(tmp_path, monkeypatch, pg_dsn):
    """A Postgres run: T1 taken by agent3, T2 open, T3 taken by agent9 (no longer in the roster)."""
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.setenv("BOARD_LIVE", "0")
    r = tmp_path / "prun"
    store.new_run(r, pg_dsn, "mac", "prun", tmp_path / "mac.lock").write_roster(ROSTER)
    for title in ("first", "second", "third"):
        assert board.main(["--run", str(r), "--seat", "user", "add", title]) == 0
    roster = {**ROSTER, "agents": {**ROSTER["agents"], "agent9": {"tab_title": "agent9"}}}
    store.store_for(r).write_roster(roster)
    assert board.main(["--run", str(r), "--seat", "agent3", "take", "T1"]) == 0
    assert board.main(["--run", str(r), "--seat", "agent9", "take", "T3"]) == 0
    store.store_for(r).write_roster(ROSTER)  # agent9 left
    log = tmp_path / "sent.jsonl"
    monkeypatch.setenv("FAKE_SEND_LOG", str(log))
    monkeypatch.setenv("BOARD_TEAM_PY", str(script(tmp_path / "team.py", FAKE_SEND)))
    return r


@pytest.fixture
def served(prun):
    server = ThreadingHTTPServer(("127.0.0.1", 0), board_server.handler(prun, "127.0.0.1"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(url: str, fields: dict[str, str], origin: str | None = "same", body: bytes | None = None):
    data = body if body is not None else urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url + "/comment", data=data, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    if origin:
        req.add_header("Origin", url if origin == "same" else origin)
    try:
        r = urllib.request.build_opener(NoRedirect).open(req, timeout=10)
        return r.status, dict(r.headers), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode()


def said(headers: dict) -> str:
    q = urllib.parse.urlsplit(headers["Location"]).query
    return urllib.parse.parse_qs(q)["said"][0]


def sends(prun: Path) -> list[list[str]]:
    log = prun.parent / "sent.jsonl"
    return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []


def test_get_run_names_the_run_and_pid(served, prun):
    got = json.loads(urllib.request.urlopen(served + "/run", timeout=5).read())
    assert got == {"run": str(prun.resolve()), "pid": os.getpid(), "scripts": str(SCRIPTS)}


@pytest.mark.parametrize("bind", ["127.0.0.1", "localhost", "::1", "100.9.9.9"])
def test_sandbox_localhost_alias_obeys_port_and_origin(tmp_path, monkeypatch, bind):
    monkeypatch.setenv("BOARD_TAILSCALE", str(script(tmp_path / "tailscale", FAKE_TAILSCALE)))
    monkeypatch.setenv("FAKE_SELF_USER", "7")
    with ThreadingHTTPServer(("127.0.0.1", 0), board_server.handler(tmp_path, bind)) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        port = server.server_port
        alias = "123e4567-e89b-12d3-a456-426614174000.localhost"
        host = f"{alias}:{port}"

        def request(method, authority, origin=None):
            connection = HTTPConnection("127.0.0.1", port, timeout=1)
            try:
                headers = {"Host": authority}
                if origin is not None:
                    headers["Origin"] = origin
                path = "/run" if method == "GET" else "/comment"
                body = b"id=T1&text=hi" if method == "POST" else None
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                response.read()
                return response.status, dict(response.headers)
            finally:
                connection.close()

        try:
            if bind == "100.9.9.9":
                assert request("GET", host)[0] == 403
                assert request("POST", host, f"http://{host}")[0] == 403
                return
            status, _ = request("GET", host)
            assert status == 200
            assert request("GET", f"board.{alias.upper()}.:{port}")[0] == 200
            status, headers = request("POST", host, f"http://{host}")
            assert status == 303 and "comments need the Postgres record" in said(headers)
            for origin in (None, f"http://localhost:{port}"):
                assert request("POST", host, origin)[0] == 403

            wrong_port = 1 if port != 1 else 2
            for authority in (
                f"{alias}:{wrong_port}", alias, "", f"evil.example:{port}", f"localhost.evil.com:{port}",
                f".localhost:{port}", f"board..localhost:{port}", f"-board.localhost:{port}",
                f"board-.localhost:{port}", f"board_name.localhost:{port}", f"{'a' * 64}.localhost:{port}",
                f"{'a' * 63}.{'b' * 63}.{'c' * 63}.{'d' * 63}.localhost:{port}",
            ):
                assert request("GET", authority)[0] == 403, authority
                assert request("POST", authority, f"http://{authority}")[0] == 403, authority
        finally:
            server.shutdown()
            thread.join(timeout=1)


def test_the_page_has_the_comment_boxes_and_shows_the_notice_once(served):
    _, headers, _ = post(served, {"id": "NOPE", "text": "<b>"})  # a refusal the server wrote
    text = urllib.request.urlopen(served + headers["Location"], timeout=5).read().decode()
    assert 'action="/comment"' in text and "not saved on NOPE" in text


def test_a_notice_this_server_did_not_write_is_not_shown(served):
    # a link like /?said=... from anywhere else must not put words on the board
    forged = served + "/?said=" + urllib.parse.quote("agent3 was messaged") + "&sig=00"
    unicode_sig = forged.replace("&sig=00", "&sig=%C3%A9")  # compare_digest refuses non-ASCII str
    for url in (forged, forged.split("&", 1)[0], unicode_sig):
        page = urllib.request.urlopen(url, timeout=5)
        assert page.status == 200 and "agent3 was messaged" not in page.read().decode()


def test_a_negative_content_length_is_refused(served, prun):
    port = served.rsplit(":", 1)[1]
    host = f"127.0.0.1:{port}".encode()
    with socket.create_connection(("127.0.0.1", int(port)), timeout=5) as s:
        s.sendall(
            b"POST /comment HTTP/1.1\r\nHost: " + host + b"\r\nOrigin: http://" + host
            + b"\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: -1\r\n"
            b"Connection: close\r\n\r\nid=T1&text=" + b"x" * 100
        )
        s.shutdown(socket.SHUT_WR)  # without a cap, read(-1) takes everything up to here
        reply = s.makefile("rb").read().decode()
    assert reply.split(" ", 2)[1] == "400" and store.store_for(prun).comments() == []


def test_a_stalled_post_is_dropped(prun, monkeypatch):
    monkeypatch.setattr(board_server, "REQUEST_TIMEOUT_S", 0.1, raising=False)
    server = ThreadingHTTPServer(("127.0.0.1", 0), board_server.handler(prun, "127.0.0.1"))
    threading.Thread(target=lambda: server.serve_forever(0.01), daemon=True).start()  # shutdown() waits one poll
    port = server.server_address[1]
    host = f"127.0.0.1:{port}".encode()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(
                b"POST /comment HTTP/1.1\r\nHost: " + host + b"\r\nOrigin: http://" + host
                + b"\r\nContent-Length: 100\r\n\r\nid=T1"  # promises 100 bytes, sends 5
            )
            try:
                got = s.recv(1024)
            except TimeoutError:
                got = None  # still held open after 5 s
        assert got == b""
    finally:
        server.shutdown()
        server.server_close()


def test_a_cross_site_post_asks_tailscale_nothing(prun, tmp_path, monkeypatch):
    log = tmp_path / "ts.log"
    monkeypatch.setenv("BOARD_TAILSCALE", str(script(tmp_path / "tailscale", FAKE_TAILSCALE)))
    monkeypatch.setenv("FAKE_TS_LOG", str(log))
    monkeypatch.setenv("FAKE_PEER_USER", "7")
    monkeypatch.setenv("FAKE_SELF_USER", "7")
    server = ThreadingHTTPServer(("127.0.0.1", 0), board_server.handler(prun, "100.9.9.9"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        code, _, _ = post(url, {"id": "T1", "text": "hi"}, origin="http://evil.example")
    finally:
        server.shutdown()
        server.server_close()
    assert code == 403 and not log.exists()


def test_a_comment_is_saved_and_messages_the_holder(served, prun):
    code, headers, _ = post(served, {"id": "T1", "text": "hi\r\nthere"})
    assert code == 303
    assert headers["Location"].startswith("/?said=") and headers["Location"].endswith("#t-T1")
    assert said(headers) == "comment saved on T1, sent to agent3"
    got = store.store_for(prun).comments("T1")
    assert [(c["by"], c["body"]) for c in got] == [("user", "hi\nthere")]
    (argv,) = sends(prun)
    assert argv[:4] == ["--run", str(prun), "send", "agent3"] and argv[-2:] == ["--from", "user"]
    assert argv[4] == "The user commented on T1 (first): hi there · all of it: board.py comments T1"


# a send that waits until the test lets it go
HELD_SEND = FAKE_SEND.replace("with open", """import time
while not os.path.exists(os.environ["FAKE_SEND_GO"]):
    time.sleep(0.01)
with open""", 1)


@pytest.fixture
def held(prun, tmp_path, monkeypatch):
    """Sends wait for this file."""
    monkeypatch.setenv("FAKE_SEND_GO", str(tmp_path / "go"))
    monkeypatch.setenv("BOARD_TEAM_PY", str(script(tmp_path / "team.py", HELD_SEND)))
    yield tmp_path / "go"
    (tmp_path / "go").touch()


def from_the_page(url: str, fields: dict[str, str]):
    """A comment as the page's script posts it; the answer is read line by line."""
    req = urllib.request.Request(url + "/comment", data=urllib.parse.urlencode(fields).encode(), method="POST")
    req.add_header("Origin", url)
    req.add_header("Accept", board_server.NDJSON)
    return urllib.request.urlopen(req, timeout=5)


def test_the_page_hears_a_comment_is_saved_before_its_seat_is_told(served, prun, held):
    with from_the_page(served, {"id": "T1", "text": "<b>hi"}) as answer:
        first = json.loads(answer.readline())
        assert first["saved"] and first["said"] == "comment saved on T1" and sends(prun) == []
        assert "<summary>1 comment</summary>" in first["comments"] and "&lt;b&gt;hi" in first["comments"]
        held.touch()
        assert json.loads(answer.readline()) == {"said": "comment saved on T1, sent to agent3"}
        assert answer.readline() == b""


def test_a_page_closed_once_its_comment_is_saved_still_has_its_seat_told(served, prun, held):
    with from_the_page(served, {"id": "T1", "text": "hi"}) as answer:
        assert json.loads(answer.readline())["saved"]
    held.touch()
    until = time.monotonic() + 5
    while not sends(prun) and time.monotonic() < until:
        time.sleep(0.01)
    assert [argv[3] for argv in sends(prun)] == ["agent3"]


def test_the_page_hears_why_a_comment_was_not_saved(served, prun):
    with from_the_page(served, {"id": "NOPE", "text": "hi"}) as answer:
        (line,) = answer.read().splitlines()
    assert json.loads(line)["saved"] is False and "no ticket 'NOPE'" in json.loads(line)["said"]
    assert sends(prun) == []


def test_a_long_comment_is_sent_whole(served, prun):
    post(served, {"id": "T1", "text": "x" * 400})
    (argv,) = sends(prun)
    assert ("x" * 400) in argv[4] and "…" not in argv[4]


def test_a_roster_that_cannot_be_read_after_saving_still_gives_the_saved_notice(served, prun, monkeypatch):
    def down(run):
        raise pg.PgError("connection lost")

    monkeypatch.setattr(board, "roster", down)
    code, headers, _ = post(served, {"id": "T1", "text": "hi"})
    assert code == 303 and said(headers).startswith("comment saved on T1, nobody was messaged")
    assert len(store.store_for(prun).comments("T1")) == 1 and sends(prun) == []


class AsPort80(ThreadingHTTPServer):
    def server_bind(self) -> None:
        super().server_bind()
        self.server_address = ("127.0.0.1", 80)  # what the handler sees of a server on HTTP's port


def bare_host_request(port: int, method: str, path: str, body: bytes = b"") -> str:
    """One request whose Host and Origin leave the port off, as a browser does for port 80."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(
            f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: http://127.0.0.1\r\n"
            f"Content-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n".encode() + body
        )
        return s.makefile("rb").read().decode()


def test_a_host_without_a_port_is_taken_only_by_a_server_on_the_default_port(prun, served):
    server = AsPort80(("127.0.0.1", 0), board_server.handler(prun, "127.0.0.1"))
    threading.Thread(target=lambda: server.serve_forever(0.01), daemon=True).start()
    try:
        port = server.socket.getsockname()[1]
        assert bare_host_request(port, "GET", "/board.md").split(" ", 2)[1] == "200"
        reply = bare_host_request(port, "POST", "/comment", b"id=T1&text=hi")
        assert reply.split(" ", 2)[1] == "303"
        assert [c["body"] for c in store.store_for(prun).comments("T1")] == ["hi"]
    finally:
        server.shutdown()
        server.server_close()
    other = int(served.rsplit(":", 1)[1])  # a server on any other port still wants the port named
    assert bare_host_request(other, "GET", "/board.md").split(" ", 2)[1] == "403"
    assert bare_host_request(other, "POST", "/comment", b"id=T1&text=again").split(" ", 2)[1] == "403"
    assert len(store.store_for(prun).comments("T1")) == 1


def test_an_open_ticket_messages_the_orchestrator(served, prun):
    code, headers, _ = post(served, {"id": "T2", "text": "later"})
    assert code == 303 and said(headers) == "comment saved on T2, sent to orchestrator"
    assert sends(prun)[0][3] == "orchestrator"


def test_a_seat_not_in_the_roster_falls_back_to_the_orchestrator(served, prun):
    code, headers, _ = post(served, {"id": "T3", "text": "who has this?"})
    assert code == 303 and sends(prun)[0][3] == "orchestrator"


@pytest.mark.parametrize("went", ["UNSEEN", "UNLOGGED"])  # not seen to land; or sent, not logged
def test_a_send_that_went_is_not_called_failed(served, prun, monkeypatch, went):
    monkeypatch.setenv("FAKE_SEND_EXIT", str(getattr(board_server.team, went)))
    _, headers, _ = post(served, {"id": "T1", "text": "hi"})
    assert "not messaged" not in said(headers)


def test_a_message_held_for_a_seat_with_an_open_prompt_is_not_called_sent(served, prun, monkeypatch):
    monkeypatch.setenv("FAKE_SEND_OUT", "held for agent3, blocked: sent once its open prompt is gone (x.json)")
    _, headers, _ = post(served, {"id": "T1", "text": "hi"})
    assert said(headers) == "comment saved on T1, held for agent3, blocked: sent once its open prompt is gone (x.json)"


def test_a_failed_send_keeps_the_comment_and_says_so(served, prun, monkeypatch):
    monkeypatch.setenv("FAKE_SEND_EXIT", "1")
    code, headers, _ = post(served, {"id": "T1", "text": "hi"})
    assert code == 303
    assert said(headers) == "comment saved on T1, agent3 was not messaged: agent3: the pane is busy"
    assert len(store.store_for(prun).comments("T1")) == 1


@pytest.mark.parametrize("origin", [None, "http://evil.example"])
def test_a_post_without_a_matching_origin_is_refused(served, prun, origin):
    code, _, text = post(served, {"id": "T1", "text": "hi"}, origin=origin)
    assert code == 403 and "origin" in text.lower()
    assert store.store_for(prun).comments() == [] and sends(prun) == []


def test_a_post_by_another_host_name_is_refused(served, prun):
    # a page on another site whose name was pointed at this address (DNS rebinding) sends
    # Origin and Host that agree with each other but are not this board's
    port = served.rsplit(":", 1)[1]
    with socket.create_connection(("127.0.0.1", int(port)), timeout=5) as s:
        body = b"id=T1&text=hi"
        s.sendall(
            b"POST /comment HTTP/1.1\r\nHost: evil.example:" + port.encode() + b"\r\n"
            b"Origin: http://evil.example:" + port.encode() + b"\r\n"
            b"Content-Type: application/x-www-form-urlencoded\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body
        )
        reply = s.makefile("rb").read().decode()
    assert reply.startswith("HTTP/1.0 403") or reply.startswith("HTTP/1.1 403")
    assert store.store_for(prun).comments() == []


@pytest.mark.parametrize("path", ["/", "/board.md", "/run"])
def test_a_page_asked_for_by_another_host_name_is_refused(served, path):
    # DNS rebinding: a site whose name now points at this address must not read the board
    port = served.rsplit(":", 1)[1]
    with socket.create_connection(("127.0.0.1", int(port)), timeout=5) as s:
        s.sendall(
            b"GET " + path.encode() + b" HTTP/1.1\r\nHost: evil.example:" + port.encode()
            + b"\r\nConnection: close\r\n\r\n"
        )
        reply = s.makefile("rb").read().decode()
    assert reply.split(" ", 2)[1] == "403" and "T1" not in reply
    assert urllib.request.urlopen(served + path, timeout=5).status == 200  # its own name still reads


def test_a_tagged_tailnet_node_may_not_post(tmp_path, monkeypatch):
    # a tagged node is owned by no person; when this machine is tagged too, the user ids agree
    monkeypatch.setenv("BOARD_TAILSCALE", str(script(tmp_path / "tailscale", FAKE_TAILSCALE)))
    monkeypatch.setenv("FAKE_PEER_USER", "7")
    monkeypatch.setenv("FAKE_SELF_USER", "7")
    monkeypatch.setenv("FAKE_PEER_TAGS", "tag:server")
    why = board_server.may_post("100.9.9.9", "100.1.2.3")
    assert why and "tagged" in why


def test_a_body_over_the_cap_is_refused(served, prun):
    code, _, _ = post(served, {}, body=b"id=T1&text=" + b"x" * board_server.MAX_BODY)
    assert code == 413 and store.store_for(prun).comments() == []


def test_a_full_length_unicode_comment_fits_the_cap(served, prun):
    # 2000 CJK characters are within the comment limit but urlencode to about 18 KB
    text = "漢" * board.COMMENT_MAX
    code, headers, _ = post(served, {"id": "T1", "text": text})
    assert code == 303 and said(headers).startswith("comment saved on T1")
    assert [c["body"] for c in store.store_for(prun).comments()] == [text]


def test_a_refused_comment_comes_back_as_the_notice(served, prun):
    code, headers, _ = post(served, {"id": "NOPE", "text": "hi"})
    assert code == 303 and said(headers).startswith("not saved on NOPE: no ticket 'NOPE'")
    code, headers, _ = post(served, {"id": "T1", "text": "   "})
    assert said(headers) == "not saved on T1: a comment must not be empty"
    assert sends(prun) == []


@pytest.mark.parametrize(
    "bind, peer, peer_user, self_user, ts_exit, allowed",
    [
        ("127.0.0.1", "127.0.0.1", 1, 1, 0, True),
        ("127.0.0.1", "100.1.2.3", 1, 1, 0, False),
        ("100.9.9.9", "100.1.2.3", 7, 7, 0, True),
        ("100.9.9.9", "100.1.2.3", 7, 8, 0, False),
        ("100.9.9.9", "100.1.2.3", 7, 7, 1, False),
    ],
)
def test_may_post(tmp_path, monkeypatch, bind, peer, peer_user, self_user, ts_exit, allowed):
    monkeypatch.setenv("BOARD_TAILSCALE", str(script(tmp_path / "tailscale", FAKE_TAILSCALE)))
    monkeypatch.setenv("FAKE_PEER_USER", str(peer_user))
    monkeypatch.setenv("FAKE_SELF_USER", str(self_user))
    monkeypatch.setenv("FAKE_TS_EXIT", str(ts_exit))
    why = board_server.may_post(bind, peer)
    assert (why is None) == allowed
    if ts_exit:
        assert "tailscale" in why


def test_a_tailnet_board_takes_its_ip_and_its_tailnet_names_as_hosts(tmp_path, monkeypatch):
    monkeypatch.setenv("BOARD_TAILSCALE", str(script(tmp_path / "tailscale", FAKE_TAILSCALE)))
    monkeypatch.setenv("FAKE_SELF_USER", "7")
    assert board_server.board_hosts("100.9.9.9") == {
        "100.9.9.9", "server", "server.tail1234.ts.net",
    }
    assert board_server.board_hosts("127.0.0.1") == {"127.0.0.1", "localhost"}


# ------------------------------------------------------------------------------------- ensure


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_on(url: str) -> dict:
    return json.loads(urllib.request.urlopen(url + "run", timeout=5).read())


@pytest.fixture
def started():
    pids: list[int] = []
    yield pids
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def other_run(tmp_path: Path, pg_dsn: str) -> Path:
    r = tmp_path / "other"
    store.new_run(r, pg_dsn, "mac", "other", tmp_path / "mac.lock").write_roster(ROSTER)
    return r


def test_ensure_starts_one_server_and_leaves_it_running_for_the_same_run(prun, started):
    port = free_port()
    url = board_server.ensure(prun, "127.0.0.1", port)
    assert url == f"http://127.0.0.1:{port}/"
    first = run_on(url)
    started.append(first["pid"])
    assert first["run"] == str(prun.resolve()) and first["pid"] != os.getpid()
    assert board_server.ensure(prun, "127.0.0.1", port) == url
    assert run_on(url)["pid"] == first["pid"]  # left running, not restarted
    assert (prun / "locks" / "board-server.log").exists()


def test_ensure_replaces_another_runs_server(prun, started, tmp_path, pg_dsn):
    port = free_port()
    url = board_server.ensure(other_run(tmp_path, pg_dsn), "127.0.0.1", port)
    old = run_on(url)["pid"]
    started.append(old)
    assert board_server.ensure(prun, "127.0.0.1", port) == url
    now = run_on(url)
    started.append(now["pid"])
    assert now["run"] == str(prun.resolve()) and now["pid"] != old
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(old, 0)


class Restarted(Exception):
    pass


@pytest.mark.parametrize("loads", [True, False])
def test_the_server_starts_itself_again_when_its_scripts_change(tmp_path, monkeypatch, loads):
    (tmp_path / "board_server.py").write_text("x = 1\n")
    monkeypatch.setattr(board_server, "SCRIPTS", tmp_path)
    runs = []

    def execv(*args):
        runs.append(args)
        raise Restarted  # the real one never returns

    monkeypatch.setattr(board_server.os, "execv", execv)
    server = board_server.Server(("127.0.0.1", 0), SimpleHTTPRequestHandler)
    try:
        server.loaded = board_server.code()
        server.service_actions()
        assert runs == []
        (tmp_path / "board_server.py").write_text("x = 22\n" if loads else "x = (\n")
        os.utime(tmp_path / "board_server.py", ns=(1, 1))
        if loads:
            with pytest.raises(Restarted):
                server.service_actions()
        else:
            server.service_actions()  # code that does not load is left
        server.service_actions()  # and tried once
        assert len(runs) == loads
    finally:
        server.server_close()


def test_ensure_replaces_this_runs_server_from_another_copy_of_the_plugin(prun, started, monkeypatch):
    port = free_port()
    url = board_server.ensure(prun, "127.0.0.1", port)
    old = run_on(url)
    started.append(old["pid"])
    probe = board_server.probe
    elsewhere = lambda u: (lambda g: g and (g | {"scripts": "/old"} if g["pid"] == old["pid"] else g))(probe(u))
    monkeypatch.setattr(board_server, "probe", elsewhere)
    assert board_server.ensure(prun, "127.0.0.1", port) == url
    started.append(run_on(url)["pid"])
    assert run_on(url)["pid"] != old["pid"]


@pytest.mark.parametrize("pid", [0, -1, 1, True])
def test_ensure_does_not_signal_a_pid_it_cannot_trust(prun, monkeypatch, pid):
    # os.kill(0) signals this process group, os.kill(-1) every process of this user
    killed: list[int] = []
    monkeypatch.setattr(board_server.os, "kill", lambda p, _s: killed.append(p))

    class Liar(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"run": "/elsewhere", "pid": pid}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    other = ThreadingHTTPServer(("127.0.0.1", 0), Liar)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        with pytest.raises(board_server.ServerError, match="taken by another program"):
            board_server.ensure(prun, "127.0.0.1", other.server_address[1])
    finally:
        other.shutdown()
        other.server_close()
    assert killed == []


def test_ensure_refuses_a_port_held_by_something_else(prun, tmp_path):
    other = ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        with pytest.raises(board_server.ServerError, match="taken by another program"):
            board_server.ensure(prun, "127.0.0.1", other.server_address[1])
    finally:
        other.shutdown()
        other.server_close()
