#!/usr/bin/env python3
"""slack: the team's bot in Slack, where the orchestrator and the team's person talk about what it needs from them.

  slack.py --run RUN_DIR

It runs in the team's `slack` tab, which orchestra.py opens for a Postgres run when $TEAM_SLACK_TOKEN and
$TEAM_SLACK_USER are set. A ticket the orchestrator is blocked on (`board block ID WHY --human`) gets a thread, under
the team's name and with a mention of the person, in the one channel the app was invited to. What they reply there
becomes their comment on that ticket, as if they had typed it on the board's page, and what the orchestrator then writes
on the ticket (a comment, a note, why it reopened it, its next question) goes in the thread. Nobody else's reply is
taken: an answer steers agents that run without asking. A question a seat works on past (--keep) opens no thread.

$TEAM_SLACK_TOKEN is the app's bot token (docs/slack.md has its scopes) and $TEAM_SLACK_USER the person's member ID.
RUN_DIR/slack.json keeps which thread is which ticket's, and how far each was read on both sides. What the orchestrator
writes wakes this (wake.py). Slack is asked for replies, with one call for all the threads: every LIVE seconds while
there is talk in one, else every EVERY seconds. It cannot push them here: it hands each message to any one of an app's
open connections, and every team has its own.
"""

from __future__ import annotations

import argparse
import html
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import board
import board_server
import human
import pg
import secrets_hidden
import store
import wake

API = "https://slack.com/api/"
# Every lane asks through the same app: Slack writes of about 50 of these calls a minute for one, and took 100 in 50 s (2026-12-29).
EVERY = 10
LIVE = 2
TALK = 600  # for this many seconds after a thread's newest message there is talk in it
FAILURES = (board.BoardError, pg.PgError, OSError, http.client.HTTPException, ValueError)


class SlackError(OSError):
    """Slack's own answer that it will not do it."""


def ask(method: str, **fields: str | int) -> dict[str, Any]:
    request = urllib.request.Request(API + method, urllib.parse.urlencode(fields).encode())
    # unredirected: not sent on to another host
    request.add_unredirected_header("Authorization", f"Bearer {os.environ['TEAM_SLACK_TOKEN'].strip()}")
    with urllib.request.urlopen(request, timeout=20) as reply:
        answer = json.load(reply)
    if not answer.get("ok"):
        raise SlackError(f"{method}: {answer.get('error')}")
    return answer


def messages(method: str, **fields: str | int) -> Iterator[dict[str, Any]]:
    """Each message of a channel or a thread, whatever number of pages they come in."""
    while True:
        page = ask(method, limit=999, **fields)
        yield from page["messages"]
        fields["cursor"] = (page.get("response_metadata") or {}).get("next_cursor") or ""
        if not fields["cursor"]:
            return


def the_channel() -> str:
    # with a bot's token this is the channels the bot is in
    found = ask("users.conversations", types="public_channel,private_channel", exclude_archived="true", limit=100)["channels"]
    if len(found) != 1:
        raise SlackError(f"the app is in {len(found)} channels, and posts in the one it is in: /invite it to just that one")
    return str(found[0]["id"])


def post(run: Path, channel: str, text: str, thread: str = "", mention: bool = False) -> str:
    text = html.escape(secrets_hidden.hide(text), quote=False)
    if mention:
        text = f"<@{os.environ['TEAM_SLACK_USER']}> {text}"
    under = {"thread_ts": thread} if thread else {}
    name = store.store_for(run).team
    return str(ask("chat.postMessage", channel=channel, text=text, username=name, unfurl_links="false", **under)["ts"])


def plain(text: str) -> str:
    """A message as it was typed: Slack writes a link as <address|label>, and & < > as HTML does."""
    return html.unescape(re.sub(r"<(https?://[^|>]+)(?:\|[^>]*)?>", r"\1", text))


def threads(run: Path) -> list[dict[str, Any]]:
    path = run / "slack.json"
    return json.loads(path.read_text()) if path.exists() else []


def keep(run: Path, rows: list[dict[str, Any]]) -> None:
    """Called right after each step. A tab that ends in between does that step again: twice is better than never."""
    board.write_atomic(run / "slack.json", json.dumps(rows, indent=2) + "\n")


def asks(e: dict[str, Any]) -> bool:
    return e["op"] == "block" and bool(e.get("human")) and not e.get("keep")


def say(run: Path, channel: str) -> None:
    """Open a thread for each ticket that waits on the person and has none, when the orchestrator asked in this run: what
    a carried board's earlier runs asked is no news."""
    rows, st = threads(run), store.store_for(run)
    events = board.read_events(run)[0]
    for t in board.fold(events).values():
        if t["state"] != "waiting" or any(r["ticket"] == t["id"] for r in rows):
            continue
        its = [e for e in events if str(e["id"]) == t["id"]]
        at = max((i for i, e in enumerate(its) if asks(e)), default=None)  # none: it was asked before 0.8.0 (board.fold)
        if at is None or its[at].get("by") != "orchestrator" or not board.ours(its[at], st.run_id):
            continue
        asked = board.parse_ts(its[at]["ts"])
        before = [c["n"] for c in st.comments(t["id"]) if board.parse_ts(c["ts"]) < asked]
        ts = post(run, channel, f"*{t['id']}* {t['title']}\n{its[at].get('text') or ''}", mention=True)
        rows.append({
            "ticket": t["id"], "channel": channel, "thread": ts, "heard": ts, "last": ts, "saved": False, "owed": "",
            "events": at + 1, "comments": max(before, default=0),
        })  # fmt: skip
        keep(run, rows)
        tell(f"asked {t['id']}")


def words(it: dict[str, Any]) -> str:
    """A comment, or an event's text with what the event did, unless it is only a note or a question."""
    text = str(it.get("body") or it.get("text") or "")
    if "body" in it or it["op"] == "note" or asks(it):
        return text
    did = board.OP_TEXT[it["op"]].capitalize()
    return f"{did}: {text}" if text else f"{did}."


def answer(run: Path, channel: str) -> None:
    """Put in each thread what the orchestrator has written on its ticket since."""
    rows, st = threads(run), store.store_for(run)
    for row in rows:
        if row["channel"] != channel:
            continue
        events = board.read_events(run, row["ticket"])[0]
        new = [("events", i, e) for i, e in enumerate(events, 1) if i > row["events"] and e["op"] in wake.SLACK_OPS]
        new += [("comments", c["n"], c) for c in st.comments(row["ticket"]) if c["n"] > row["comments"]]
        # Events are stamped to the second: in the same one, what was said comes before what was done.
        for kind, at, it in sorted(new, key=lambda n: (board.parse_ts(n[2]["ts"]).replace(microsecond=0), n[0], n[1])):
            if it["by"] == "orchestrator" and (text := words(it)):
                row["last"] = post(run, channel, text, row["thread"], mention="op" in it and asks(it))
                tell(f"{row['ticket']}: the orchestrator's words are in its thread")
            row[kind] = at
            keep(run, rows)


def hear(run: Path, channel: str) -> None:
    """Pass on each new reply. The channel's history gives every thread's newest one, so only a thread with news is read."""
    rows = threads(run)
    mine = {r["thread"]: r for r in rows if r["channel"] == channel}
    if not mine:
        return
    for row in mine.values():  # what a failed call left unsaid
        settle(run, rows, row)
    # One call for up to 999 messages since this run's first question: a run does not see a second page of its own.
    for m in messages("conversations.history", channel=channel, oldest=min(mine), inclusive="true"):
        row = mine.get(m["ts"])
        if row is None or m.get("latest_reply", "") <= row["heard"]:
            continue
        for reply in list(messages("conversations.replies", channel=channel, ts=row["thread"], oldest=row["heard"])):
            if reply["ts"] <= row["heard"]:  # the question itself comes with every read
                continue
            if reply.get("user") != os.environ["TEAM_SLACK_USER"] or reply.get("bot_id"):
                row["heard"] = reply["ts"]
                keep(run, rows)
                continue
            text, ticket, refused = plain(reply.get("text") or ""), None, ""
            try:
                ticket = board.add_comment(run, human.seat(), row["ticket"], text)
            except board.BoardError as e:  # no words in it, or the team has ended
                refused = str(e)
            first, row["saved"] = not row["saved"], row["saved"] or bool(ticket)
            row["heard"] = row["last"] = reply["ts"]  # before the rest, which may fail: an answer is saved once
            keep(run, rows)
            shows = f" · from Slack, where the orchestrator's notes and comments on {row['ticket']} show"
            went = board_server.notify(run, ticket, text, shows) if ticket else ""
            said = f"Saved on {row['ticket']}, {went}." if ticket else f"Not saved: {refused}."
            tell(f"{row['ticket']}: {said}")
            if reply.get("files"):
                said += " The attachment stays here: a comment has only words."
            elif not first and went.startswith("sent to"):  # said once: in a conversation only trouble is worth a line
                continue
            row["owed"] = said
            keep(run, rows)
            settle(run, rows, row)


def settle(run: Path, rows: list[dict[str, Any]], row: dict[str, Any]) -> None:
    """Say in its thread what became of a reply. Kept until Slack took it: an answer that was not saved is not lost in silence."""
    if row["owed"]:
        post(run, row["channel"], row["owed"], row["thread"])
        row["owed"] = ""
        keep(run, rows)


def talk(run: Path) -> bool:
    return any(time.time() - float(r["last"]) < TALK for r in threads(run))


def tell(line: str) -> None:
    print(f"{time.strftime('%H:%M')} {line}", flush=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="slack.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", required=True, type=Path)
    run = p.parse_args(argv).run.expanduser().resolve()
    if missing := [v for v in ("TEAM_SLACK_TOKEN", "TEAM_SLACK_USER") if not os.environ.get(v)]:
        print(f"slack.py: set {' and '.join(missing)} in this shell", file=sys.stderr)
        return 2
    rfd, _ = wake.open_fifo(run, "slack")
    channel, look = "", {"q"}
    while run.is_dir():
        pause = EVERY
        try:
            if not channel:  # before there is a question: what is set up wrong shows here at the start
                channel = the_channel()
                tell("listening: the orchestrator's questions go to Slack, and what you two say in their threads goes both ways")
            if "q" in look:
                say(run, channel)
            if look:
                answer(run, channel)
                look = set()
            hear(run, channel)
            if talk(run):
                pause = LIVE
        except FAILURES as e:  # what failed is tried again: nothing counts as asked or heard before it is
            limited = isinstance(e, urllib.error.HTTPError) and e.code == 429
            if limited:
                pause = int(e.headers.get("Retry-After") or EVERY)
            tell(f"{e}; trying again in {pause} s")
            if limited:  # waited out whole, with no wake-up: Slack counts what comes sooner too
                time.sleep(pause)
                pause = 0
        look |= wake.wait(rfd, pause)
    return 0


if __name__ == "__main__":
    sys.exit(main())
