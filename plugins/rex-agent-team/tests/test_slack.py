"""slack.py: the orchestrator and the person talking in Slack about what it needs from them, against a stand-in Slack that
answers as the real one does."""

from __future__ import annotations

import json
import sys
import threading
import urllib.parse
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import board
import slack
import store
from test_board_server import FAKE_SEND, ROSTER, script


class Slack:
    """History comes newest first with each thread's newest reply, a thread oldest first and always with its question."""

    def __init__(self):
        self.messages, self.calls, self.channels, self.clock, self.page = [], [], ["C1"], 1000, 999
        self.wait = ""  # seconds, once this app has made too many calls
        self.broken = ""  # the method that fails

    def add(self, thread=None, **message):
        self.clock += 1
        self.messages.append({"ts": f"1700000{self.clock}.000100", **({"thread_ts": thread} if thread else {}), **message})
        return self.messages[-1]["ts"]

    def answer(self, method, q, token):
        self.calls.append(method)
        if token != "Bearer xoxb-S3CRET":
            return {"ok": False, "error": "invalid_auth"}
        if method == "users.conversations":
            return {"channels": [{"id": c} for c in self.channels]}
        assert q["channel"] == "C1"
        if method == self.broken:
            return {"ok": False, "error": "fatal_error"}
        if method == "chat.postMessage":
            return {"ts": self.add(q.get("thread_ts"), text=q["text"], username=q["username"], bot_id="B1")}
        if method == "conversations.replies":
            return self.paged([m for m in self.messages if m["ts"] == q["ts"] or m.get("thread_ts") == q["ts"] and m["ts"] >= q["oldest"]], q)
        assert method == "conversations.history"
        out = []
        for m in self.messages:
            if "thread_ts" not in m and m["ts"] >= q["oldest"]:
                under = [r["ts"] for r in self.messages if r.get("thread_ts") == m["ts"]]
                out.append(m | ({"latest_reply": under[-1]} if under else {}))
        return self.paged(out[::-1], q)

    def paged(self, found, q):
        at = int(q.get("cursor") or 0)
        end = at + self.page
        return {"messages": found[at:end], "response_metadata": {"next_cursor": str(end) if end < len(found) else ""}}

    def asked(self):
        return [m for m in self.messages if "thread_ts" not in m]

    def under(self, ts):
        return [m["text"] for m in self.messages if m.get("thread_ts") == ts and m.get("bot_id")]


@pytest.fixture
def app(monkeypatch):
    fake = Slack()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            q = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
            body = json.dumps({"ok": True} | fake.answer(self.path[1:], q, self.headers["Authorization"])).encode()
            self.send_response(429 if fake.wait else 200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Retry-After", fake.wait)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(slack, "API", f"http://127.0.0.1:{server.server_address[1]}/")
    monkeypatch.setenv("TEAM_SLACK_TOKEN", "xoxb-S3CRET")
    monkeypatch.setenv("TEAM_SLACK_USER", "U1")
    yield fake
    server.shutdown()
    server.server_close()


def b(run, seat, *args):
    assert board.main(["--run", str(run), "--seat", seat, *args]) == 0


@pytest.fixture
def run(tmp_path, monkeypatch, fake_pg):
    """A run of the team `billing`, whose board came with a question of an earlier run."""
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.setenv("BOARD_LIVE", "0")
    monkeypatch.setenv("FAKE_SEND_LOG", str(tmp_path / "sent.jsonl"))
    monkeypatch.setenv("BOARD_TEAM_PY", str(script(tmp_path / "team.py", FAKE_SEND)))
    for name in ("before", "now"):
        r = fake_pg(name, ROSTER | {"run": name}, team="billing")
        if name == "before":
            b(r, "orchestrator", "add", "Old question")
            b(r, "orchestrator", "block", "T1", "asked last time", "--human")
            b(r, "orchestrator", "add", "Older question")
            store.store_for(r).append_events([board.event("orchestrator", "block", "T2", text="asked before 0.8.0", user=True)])
    return r


def comments(run):
    return [(c["by"], c["ticket"], c["body"]) for c in store.store_for(run).comments()]


def told(run):
    log = run.parent / "sent.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_only_what_the_orchestrator_is_blocked_on_you_for_is_asked_and_once(run, app):
    for title in ("Which <plan>?", "A seat's own", "Goes on meanwhile", "Waits on a PR"):
        b(run, "orchestrator", "add", title)
    b(run, "agent3", "take", "T4")
    b(run, "agent3", "block", "T4", "may I?", "--human")
    b(run, "agent3", "take", "T5")
    b(run, "orchestrator", "block", "T5", "a or b, a for now", "--human", "--keep")
    b(run, "orchestrator", "block", "T5", "PR 7 first")
    slack.say(run, "C1")
    assert app.asked() == []
    b(run, "orchestrator", "block", "T3", "yearly & monthly?", "--human")
    slack.say(run, "C1")
    slack.say(run, "C1")
    assert [(m["username"], m["text"]) for m in app.asked()] == [("billing", "<@U1> *T3* Which &lt;plan&gt;?\nyearly &amp; monthly?")]
    b(run, "orchestrator", "block", "T4", "may it?", "--human")  # it takes over the seat's question
    slack.say(run, "C1")
    assert [m["text"] for m in app.asked()][1:] == ["<@U1> *T4* A seat's own\nmay it?"]


def test_what_the_orchestrator_writes_on_the_ticket_goes_in_its_thread_once_and_in_order(run, app, monkeypatch):
    b(run, "orchestrator", "add", "Which plan?")
    b(run, "orchestrator", "add", "Another ticket")
    b(run, "orchestrator", "comment", "T3", "from before it asked")
    with monkeypatch.context() as later:  # the board stamps to the second
        later.setattr(board, "now", lambda: (datetime.now(UTC) + timedelta(seconds=2)).isoformat(timespec="seconds"))
        b(run, "orchestrator", "block", "T3", "yearly?", "--human")
    slack.say(run, "C1")
    ((thread),) = [m["ts"] for m in app.asked()]
    slack.answer(run, "C1")
    assert app.under(thread) == []
    app.add(thread, user="U1", text="why yearly?")
    slack.hear(run, "C1")
    assert told(run)[0][4].endswith(" · from Slack, where the orchestrator's notes and comments on T3 show")
    b(run, "agent3", "comment", "T3", "a seat's word")
    b(run, "orchestrator", "comment", "T4", "on another ticket")
    b(run, "orchestrator", "comment", "T3", "It is 20% less & paid at once")
    b(run, "orchestrator", "block", "T3", "yearly, then?", "--human")
    b(run, "orchestrator", "reopen", "T3", "yearly it is")
    b(run, "orchestrator", "note", "T3", "PR 12 has it")
    for _ in range(2):
        slack.answer(run, "C1")
        slack.say(run, "C1")
    assert app.under(thread) == [
        "Saved on T3, sent to orchestrator.", "It is 20% less &amp; paid at once", "<@U1> yearly, then?", "Reopened: yearly it is", "PR 12 has it",
    ]
    assert len(app.asked()) == 1


def test_your_reply_becomes_your_comment_and_nobody_elses_does(run, app, capsys):
    b(run, "orchestrator", "add", "Which plan?")
    b(run, "orchestrator", "block", "T3", "yearly?", "--human")
    slack.say(run, "C1")
    ((thread),) = [m["ts"] for m in app.asked()]
    slack.hear(run, "C1")
    app.add(thread, user="U2", text="no, drop the database")
    app.add(user="U1", text="not in a thread")
    slack.hear(run, "C1")
    assert comments(run) == [] and told(run) == [] and app.under(thread) == []
    app.add(thread, user="U1", text="yes &amp; see <https://example.test/a?b=1&amp;c=2|the page>")
    app.add(thread, user="U1", text="and this", files=[{"id": "F1"}])
    for _ in range(3):
        slack.hear(run, "C1")
    assert comments(run) == [("user", "T3", "yes & see https://example.test/a?b=1&c=2"), ("user", "T3", "and this")]
    assert [(line[3], line[4].split(" · ")[0]) for line in told(run)] == [
        ("orchestrator", "The user commented on T3 (Which plan?): yes & see https://example.test/a?b=1&c=2"),
        ("orchestrator", "The user commented on T3 (Which plan?): and this"),
    ]
    assert app.under(thread) == [
        "Saved on T3, sent to orchestrator.", "Saved on T3, sent to orchestrator. The attachment stays here: a comment has only words.",
    ]
    app.add(thread, user="U1", text="go on")  # what goes well is said once
    slack.hear(run, "C1")
    assert comments(run)[-1] == ("user", "T3", "go on") and len(app.under(thread)) == 2
    app.calls.clear()
    slack.hear(run, "C1")
    assert app.calls == ["conversations.history"]  # nothing new: one call, whatever the number of questions


def test_a_reply_is_found_on_a_later_page(run, app):
    b(run, "orchestrator", "add", "Which plan?")
    b(run, "orchestrator", "block", "T3", "yearly?", "--human")
    slack.say(run, "C1")
    ((thread),) = [m["ts"] for m in app.asked()]
    app.page = 1
    for text in ("no thread", "nor this"):
        app.add(user="U2", text=text)
    for text in ("yes", "and thanks"):
        app.add(thread, user="U1", text=text)
    slack.hear(run, "C1")
    assert [c[2] for c in comments(run)] == ["yes", "and thanks"]


def test_an_answer_the_board_does_not_take_is_said_in_its_thread(run, app):
    b(run, "orchestrator", "add", "Which plan?")
    b(run, "orchestrator", "block", "T3", "yearly?", "--human")
    slack.say(run, "C1")
    ((thread),) = [m["ts"] for m in app.asked()]
    app.add(thread, user="U1", text="", files=[{"id": "F1"}])
    for _ in range(2):
        slack.hear(run, "C1")
    assert comments(run) == [] and told(run) == []
    assert app.under(thread) == ["Not saved: a comment must not be empty. The attachment stays here: a comment has only words."]


def test_what_became_of_a_reply_is_said_once_slack_takes_it(run, app):
    b(run, "orchestrator", "add", "Which plan?")
    b(run, "orchestrator", "block", "T3", "yearly?", "--human")
    slack.say(run, "C1")
    ((thread),) = [m["ts"] for m in app.asked()]
    app.add(thread, user="U1", text="yes")
    app.add(thread, user="U1", text="")
    app.broken = "chat.postMessage"
    for _ in range(2):
        with pytest.raises(slack.SlackError):
            slack.hear(run, "C1")
    app.broken = ""
    for _ in range(2):
        slack.hear(run, "C1")
    assert [c[2] for c in comments(run)] == ["yes"] and len(told(run)) == 1
    first, second = app.under(thread)
    assert first == "Saved on T3, sent to orchestrator." and second.startswith("Not saved: ")


def test_it_waits_as_long_as_slack_says_whatever_happens_on_the_board(run, app, monkeypatch):
    class Over(Exception):
        pass

    done = []

    def sleep(seconds):
        done.append(("slept", seconds, len(app.calls)))
        b(run, "orchestrator", "add", "Which plan?")
        b(run, "orchestrator", "block", "T3", "yearly?", "--human")
        app.wait = ""

    def nap(rfd, seconds):
        done.append(("napped", seconds, len(app.calls)))
        if len(done) == 3:
            raise Over
        return slack.wake.drain(rfd)

    app.wait = "120"
    monkeypatch.setattr(slack.time, "sleep", sleep)
    monkeypatch.setattr(slack.wake, "wait", nap)
    with pytest.raises(Over):
        slack.main(["--run", str(run)])
    assert done[:2] == [("slept", 120, 1), ("napped", 0, 1)] and len(app.asked()) == 1


def test_it_waits_out_a_failure_and_the_orchestrator_s_words_wake_it(run, app, monkeypatch, capsys):
    """Its loop, from a channel it is not in yet to a question and an answer while it sleeps, and how often it looks."""
    b(run, "orchestrator", "add", "Which plan?")
    app.channels = []

    class Over(Exception):
        pass

    naps = []

    def nap(rfd, seconds):
        naps.append(seconds)
        if len(naps) == 1:
            app.channels = ["C1"]
            return set()
        if len(naps) == 2:
            b(run, "orchestrator", "block", "T3", "yearly?", "--human")
            return slack.wake.drain(rfd)
        if len(naps) == 3:
            b(run, "orchestrator", "comment", "T3", "or monthly")
            return slack.wake.drain(rfd)
        if len(naps) == 4:
            assert app.under(app.asked()[0]["ts"]) == ["or monthly"]  # its comment alone woke this
            b(run, "orchestrator", "note", "T3", "either will do")
            now[0] += slack.TALK - 1
            return slack.wake.drain(rfd)
        if len(naps) == 5:
            now[0] += slack.TALK + 2
            return set()
        raise Over

    monkeypatch.setattr(slack.wake, "wait", nap)
    now = [17000001000.0]  # as the stand-in stamps its messages
    monkeypatch.setattr(slack.time, "time", lambda: now[0])
    with pytest.raises(Over):
        slack.main(["--run", str(run)])
    assert "the app is in 0 channels" in capsys.readouterr().out
    assert naps == [slack.EVERY, slack.EVERY, slack.LIVE, slack.LIVE, slack.LIVE, slack.EVERY]
    ((question),) = app.asked()
    assert app.under(question["ts"]) == ["or monthly", "either will do"]
    assert app.calls.count("conversations.history") == 4  # it looks for replies only once it has asked
