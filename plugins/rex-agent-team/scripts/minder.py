#!/usr/bin/env python3
"""minder: the script that tells seats what the run's helpers found, so that no seat watches for it.

  minder.py --run RUN_DIR [--once]

It sleeps on a named pipe (<run>/locks/minder.wake, scripts/wake.py) with an adaptive clock derived
fresh from the record each pass: up to NAG (600s) when idle, EVERY (60s) while held messages, queued
Rex inbox messages, untold mistakes or active `running` holds remain, and the exact deadline of the
next taken ticket about to go quiet, review-state background job about to stall, or held message about to pass LATE. On a wake it tells a seat each
mistake the second AI (checker.py) called out and could not tell it, sends each message `team send`
held for a seat whose open prompt is gone, types a Rex inbox message still queued for an idle seat on
another CLI than Claude, whose hooks run only in a turn, or for an idle Claude that runs without the
hooks, and releases a `running` hold as soon as its server exits. Once the
orchestrator has received its first message from its person (`board.orchestrator_started`) and its pane
is not busy, it sends the roster's lead tab one line of counts when it names a seat or ticket the run's
last `counted` row did not (`news`: free seats with a ticket they may take, idle seats with nothing at
their rung and no ticket of their own in review, taken tickets gone quiet except the orchestrator's own
and any whose `board bg` or `board ran --bg` job still runs plus non-lead review tickets whose background
job stopped updating its log, messages held over ten minutes, and tickets where the person's reply has no answer;
2026-12-09: 2h27m with no assignment),
and every NAG seconds reminds it about servers still left running. A seat counts as busy from `team assign`
on, and a line waits until NAG after the last one sent when it names no late message and no free seat that
may take a ticket the last line with a free seat did not offer (`offers`).
On turn end / StopFailure or every NAG seconds it also records seats whose screen ends on a model API error (`down`/`up`, including the
orchestrator before start so Mac `downs.sql` still alerts) and names failing workers to the lead once
started (2026-12-15: a worker seat dead 45 minutes, the orchestrator 62). Messages held past LATE for the
lead itself are recorded as `held_lead`/`held_lead_clear` for Mac `downs.sql` instead of queuing a
self-addressed late alert behind the same blocked prompt.
No model runs. The run's PRs are hooks/pr_queue.py's, which uses the GitHub helpers here (`unfinished`,
`words`, `trunk`). One minder per run; each launcher starts it, and it ends when the run's workspace is
another run's.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import holds
import human
import inbox
import pg
import secrets_hidden
import store
import team
import wake as wake_fifo

EVERY = 60  # seconds between reads
# seconds between messages about a server left running, and between counts that offer no new ticket and name no late
# message: 88 of the orchestrator's 263 turns began with a line, and 57 of those led to no action (2026-12-24); 143 of
# its 173 wakes on a free seat's line led to none, most for tickets it kept back on purpose (2026-12-25)
NAG = 600
LATE = 600  # seconds a held message waits before it is counted: one waited 4h12m (2026-12-09)
ROUND = 1200  # seconds to wait for the bots still reviewing: one hung for 76 minutes (2026-12-07)
RED = ("FAILURE", "ERROR")
# The line a seat's CLI ends its turn on when its model does not answer (captured live: Antigravity through a CLI
# API proxy, "API error (attempt 8): Error 503 Service Unavailable: auth_unavailable"). It starts the line: a reply
# that mentions an API error is no such line.
MODEL_DOWN = re.compile(
    r"^\W*(?:(?:API error|Error (?:429|5\d\d)|auth_unavailable|RESOURCE_EXHAUSTED|MALFORMED_RESPONSE"
    r"|rate_limit_error|You've hit your limit)\b|Request rejected \(429\))",
    re.IGNORECASE,
)

WROTE = "... on Comment { body bodyHTML authorAssociation author { __typename login } }"
WORDS = (
    "query($id: ID!, $after: String) { node(id: $id) { ... on PullRequestReviewThread { path line"
    f" comments(first: 100, after: $after) {{ nodes {{ url {WROTE} }} pageInfo {{ hasNextPage endCursor }} }} }}"
    f" ... on IssueComment {{ url }} ... on PullRequestReview {{ url }} {WROTE} }} }}"
)


def insider(c: dict[str, Any]) -> bool:
    """Whether a person of the repo wrote comment `c`."""
    return (c.get("author") or {}).get("__typename") == "User" and c.get("authorAssociation") in (
        "OWNER", "MEMBER", "COLLABORATOR",
    )  # fmt: skip


def pushes(login: str, cwd: str | None) -> bool:
    """Whether `login` may push to the repo gh is asked in (admin, maintain or write): a member or
    collaborator can be read-only. False when GitHub does not say."""
    argv = ["gh", "api", f"repos/{{owner}}/{{repo}}/collaborators/{login}/permission"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=cwd, timeout=60)
        got = json.loads(r.stdout) if r.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    if not isinstance(got, dict):
        return False
    return got.get("permission") in ("admin", "write") or got.get("role_name") in ("admin", "maintain", "write")


def since(when: str) -> float:
    """How many seconds ago `when` was."""
    return (datetime.now(UTC) - datetime.fromisoformat(when)).total_seconds()


def unfinished(number: int, cwd: str | None) -> list[str]:
    """Why PR `number`'s head is not reviewed yet, one reason per review bot: empty once every bot finished."""
    _, p, _ = board.whole_pr(number, cwd, None)
    return board.unreviewed(p, lambda oid: board.commit_suites(oid, cwd, None))[0]


class BotText(HTMLParser):
    """GitHub escapes examples in bodyHTML, so only rendered tags can hide findings."""

    BLOCKS = ("p", "pre", "li", "tr", "summary", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6")

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "picture" or (tag == "details" and (self.hidden or "open" not in dict(attrs))):
            self.hidden.append(tag)
        elif tag == "br" or tag in self.BLOCKS:
            self.handle_data("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        elif tag in self.BLOCKS:
            self.handle_data("\n")
        elif tag in ("th", "td"):
            self.handle_data(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def bot_text(rendered: str) -> str:
    parser = BotText()
    parser.feed(rendered)
    parser.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()


def words(key: str, cwd: str) -> str:
    """What the reviewers wrote in thread or comment `key`. A bot has to be installed on the repo."""
    n = (board.gh_graphql({"id": key}, cwd, None, WORDS).get("data") or {}).get("node") or {}
    said = n["comments"]["nodes"] if "comments" in n else [n]
    page = n.get("comments") or {}
    while (page.get("pageInfo") or {}).get("hasNextPage"):  # every comment of the thread, the finding first
        more = {"id": key, "after": page["pageInfo"]["endCursor"]}
        page = ((board.gh_graphql(more, cwd, None, WORDS).get("data") or {}).get("node") or {}).get("comments") or {}
        said += page.get("nodes") or []
    out = [f"{n['path']}:{n.get('line') or '?'}"] if n.get("path") else []
    may: dict[str, bool] = {}  # login -> whether it pushes, asked once here
    for c in said:
        who = c.get("author") or {}
        login = str(who.get("login"))
        if insider(c) and login not in may:
            may[login] = pushes(login, cwd)
        known = who.get("__typename") == "Bot" or (insider(c) and may[login])
        body = str(c.get("body")) if known else "(not a person of this repo: leave it, and tell the orchestrator)"
        if who.get("__typename") == "Bot":  # keep the finding and link, skip the bot's prompt
            body = bot_text(c["bodyHTML"])
        out += [f"{who.get('login')}: {body}", str(c.get("url"))]
    return "\n".join(out)


def send(run: Path, seat: str, text: str, by: str = "minder", when_idle: bool = False) -> bool:
    """Message a seat; whether it went. One that was not seen to land went."""
    script = Path(__file__).resolve().parent / "team.py"
    argv = [sys.executable, str(script), "--run", str(run), "send", seat, "-", "--from", by]
    if when_idle:
        argv.append("--when-idle")
    r = subprocess.run(argv, input=text, capture_output=True, text=True, check=False)
    if r.returncode:
        complain(f"{seat}: {(r.stderr or r.stdout).strip()}")
    return r.returncode in (0, team.UNSEEN, team.UNLOGGED)


def lead(run: Path) -> str:
    """The roster's orchestrator tab, read as `team send` reads the roster: a lineup may name it otherwise."""
    try:
        agents = team.run_roster(run).agents
    except (team.TeamError, pg.PgError, OSError, ValueError):
        return "orchestrator"
    return next((a.tab for a in agents if a.role == "orchestrator"), "orchestrator")


def lead_busy(run: Path) -> bool:
    """Whether the orchestrator pane is mid-turn; False when panes or roster cannot be read."""
    try:
        roster = team.run_roster(run)
        term = team.terminal(roster)
        boss = next((a for a in roster.agents if a.role == "orchestrator"), None) or next(
            (a for a in roster.agents if a.tab == "orchestrator"), None
        )
        return boss is not None and team.pane_state(term, boss) == "busy"
    except (team.TeamError, pg.PgError, OSError, ValueError):
        return False


def record(run: Path, op: str, text: str, **fields: Any) -> None:
    e = board.event("minder", op, board.NO_TICKET, text=text, **fields)
    board.change(run, lambda _: [e])


def tell(run: Path) -> None:
    """Tell each seat the mistakes the second AI called out that it has not heard of. The checks and
    the watcher both do, one at a time."""
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "tell.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        events, seats = board.read_events(run)[0], board.roster(run)
        boss = lead(run)
        called = board.mistakes(run, events)
        for m in called:
            seat = str(m["for_seat"])
            if seat not in seats:
                continue
            again = f" You have now done this {m['times']} times." if m["times"] > 1 else ""
            text = (
                f"WARNING, mistake {m['n']} ({m['kind']}): {m['what']} The line: {m['quote']!r}. {m.get('proof', '')}{again}"
                f" Do this now: {m['fix']} It is in red on the board until you answer:"
                f' `board answer {m["n"]} "<what you did, or why this is wrong>"`.'
            )
            boss_text = f"{seat} made the same mistake {m['times']} times ({m['kind']}, mistake {m['n']}): {m['what']}"
            boss_text += f' Look at it: `board hold {seat} "<why>"` stops it, `board wrong {m["n"]} "<why>"` strikes a wrong call.'
            due = [] if m["told"] else [(seat, text)]
            due += [(boss, boss_text)] if again and not m["lead"] and seat != boss else []
            for to, text in due:
                if send(run, to, " ".join(text.split()), "checker"):
                    record(run, "told", f"told mistake {m['n']}", n=m["n"], for_seat=to)


def complain(text: str) -> None:
    print(f"{datetime.now(UTC):%H:%M:%S} minder: {text}", file=sys.stderr, flush=True)


def trunk(
    run: Path,
    repo: str,
    ref: dict[str, Any],
    events: list[dict[str, Any]],
    all_events: list[dict[str, Any]] | None = None,
) -> None:
    """Report when a repo's default branch breaks, and record that and when it passes again. Checks
    still running say nothing. Red waits until the orchestrator starts so an untouched run stays quiet."""
    state = board.rollup(ref.get("target"))
    if state not in (*RED, "SUCCESS"):
        return
    was = [e for e in events if e["op"] == "trunk" and e.get("repo") == repo]
    red = state in RED
    if red == bool(was and was[-1].get("red")):
        return
    if red and not board.orchestrator_started(run, all_events if all_events is not None else events):
        return
    text = f"{ref['name']} {'is failing its checks' if red else 'passes its checks again'} at {ref['target']['oid'][:8]} in {repo}"
    if not red or send(run, lead(run), f"{text}. Find which merge broke it, and give the fix to a seat."):
        record(run, "trunk", text, repo=repo, red=red)


def nag(run: Path, send_due: bool = True, started: bool = True) -> None:
    """End any `running` hold whose server is down, and tell the lead about those still up when due and started."""
    events = board.read_events(run)[0]
    tickets = board.fold(events)
    boss: str | None = None
    for seat, rules in board.holds_now(run, events).items():
        t = tickets.get(str((rules.get("running") or {}).get("about")))
        if t is None:
            continue
        where_ = board.run_dir(t)  # the worktree, else the scratch `board bg` ran it in
        up = holds.left_running(where_, seat, run) if where_ else []
        if not up:
            board.rule(run, seat, "running", None)
        elif send_due and started:
            boss = boss or lead(run)
            send(run, boss, f"{seat} still has this running in {where_}: {', '.join(up)}. Have it stopped.")


def deliver(run: Path) -> None:
    """Send each held message whose seat no longer has an open prompt, busy or idle; a refused one stays held."""
    script = Path(__file__).resolve().parent / "team.py"
    for path in sorted((run / team.WHEN_IDLE).glob("*/*.json")):
        try:
            m = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        argv = [sys.executable, str(script), "--run", str(run), "send", m["to"], "-", "--from", m["from"], "--held"]
        argv += [*(["--log", m["log"]] if m.get("log") is not None else []), *(["--pr", m["pr"]] if m.get("pr") else [])]
        r = subprocess.run(argv, input=m["text"], capture_output=True, text=True, check=False)
        if r.returncode in (0, team.UNSEEN, team.UNLOGGED):  # it went: never send it twice
            path.unlink(missing_ok=True)
        elif r.returncode != 1:  # 1: the seat still has a prompt open; asked again at the next read
            complain(f"{m['to']}: {(r.stderr or r.stdout).strip()}")


def wake(run: Path) -> None:
    """Type each Rex inbox message still queued for an idle seat whose hooks take the inbox (team.TAKES):
    those run only in a turn, so nothing else wakes it. A Claude without the hooks (Rex.unhooked) gets all of
    its messages in one, as nothing hands it the rest mid-turn. A seat with a draft waits; a failed send is
    queued again."""
    roster = team.run_roster(run)
    term = team.terminal(roster)
    if not isinstance(term, team.Rex):
        return
    script = Path(__file__).resolve().parent / "team.py"
    for agent in roster.agents:
        if inbox.in_cooldown(run, agent.tab):
            continue
        queued = [m for _, m in inbox.messages(run, agent.tab) if m.get("state") == "queued"]
        if not queued or not (agent.harness in team.TAKES or term.unhooked(agent, run)):
            continue
        if team.pane_state(term, agent) != "idle" or team.draft(term, agent):
            continue
        for batch in [queued] if agent.harness == "claude" else [[m] for m in queued]:
            batch = [m for m in batch if inbox.withdraw(run, agent.tab, str(m["id"]))]
            if not batch:
                continue  # its hooks took it first
            sender = "minder" if agent.harness == "claude" else str(batch[0].get("from") or "orchestrator")
            # send signs it again
            body = "\n\n".join(str(m.get("body") or "").removeprefix(f"[from {sender}] ") for m in batch)
            argv = [sys.executable, str(script), "--run", str(run), "send", agent.tab, "-", "--from", sender, "--held"]
            r = subprocess.run(argv, input=body, capture_output=True, text=True, check=False)
            if r.returncode not in (0, team.UNSEEN, team.UNLOGGED):  # it went: never send it twice
                for m in batch:
                    inbox.requeue(run, agent.tab, str(m["id"]), nudge=False)  # retry on EVERY, not a self-wake spin
                if r.returncode != 1:  # 1: a prompt opened meanwhile; asked again at the next read
                    complain(f"{agent.tab}: {(r.stderr or r.stdout).strip()}")


def assignable(run: Path, seat: str, tickets: dict[str, dict[str, Any]]) -> bool:
    """Whether `team assign` would give free `seat` a ticket now: one it may take, and no PR first.
    It only reads: a seat is held or released by its own take or assign, never by this count."""
    t = board.first_free(run, seat, tickets)
    if t is None:
        return False
    try:
        board.before_take(run, seat, t, hold=False)
    except board.Refused:
        return False
    return True


def idle(run: Path, seat: str, tickets: dict[str, dict[str, Any]]) -> bool:
    """Whether free `seat` has nothing on the board at its rung, not even a ticket it may stack on one in
    review, and no PR comes first: its work is still in the tracker, or waits to be split. A seat whose own
    ticket is in review waits on that round, so it is not idle. It only reads."""
    if any(t["state"] == "review" and t["owner"] == seat for t in tickets.values()):
        return False
    if board.first_free(run, seat, tickets) is not None:
        return False
    for t in tickets.values():
        if board.stacked_on(t, tickets) and not t["waits_on"] and not t["stop"] and not board.above(run, seat, t):
            return False
    try:
        board.before_take(run, seat, None, hold=False)
    except board.Refused:
        return False
    return True


def ready(run: Path) -> set[str]:
    """The seats whose pane `team assign` would type into now: not missing, busy or blocked.
    None of them when the panes cannot be read, as assign could not reach them either."""
    try:
        roster = team.run_roster(run)
        tmux = team.terminal(roster)
        return {a.tab for a in roster.agents if team.pane_state(tmux, a) not in ("missing", "busy", "blocked")}
    except (team.TeamError, OSError):
        return set()


def _down_marker(run: Path, seat: str) -> str:
    """Redacted failure detail from a seat's StopFailure marker, or "" when no marker exists."""
    path = run / "locks" / f"down-{team.safe_name(seat)}.json"
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return "StopFailure"
    if not isinstance(data, dict):
        return "StopFailure"
    detail = str(data.get("detail") or data.get("error") or "StopFailure").strip()
    return secrets_hidden.hide(" ".join(detail.split())) or "StopFailure"


def down(run: Path, started: bool = True) -> None:
    """Record each seat whose last turn ended on a model error (StopFailure marker or screen error),
    once per change, and name a worker to the lead once started; record it again when both the marker
    is gone and the screen no longer matches MODEL_DOWN. The orchestrator's own `down` always records
    immediately (for Mac `downs.sql`). Without a marker, a busy pane or unreadable screen is left as it is."""
    roster = team.run_roster(run)
    term = team.terminal(roster)
    boss = next((a.tab for a in roster.agents if a.role == "orchestrator"), "orchestrator")
    mine = store.store_for(run).run_id  # a team's Postgres holds every run's events
    events = [e for e in board.read_events(run)[0] if e["op"] in ("down", "up") and board.ours(e, mine)]
    for agent in roster.agents:
        seat = agent.tab
        marker = _down_marker(run, seat)
        if marker:
            line = marker
        else:
            if team.pane_state(term, agent) in ("busy", "missing"):
                continue
            said = team.last_said(term, agent)
            if said is None:
                continue
            line = said if MODEL_DOWN.search(said) else ""
        was = [e["op"] for e in events if e.get("for_seat") == seat]
        if line and was[-1:] != ["down"]:
            if agent.role != "orchestrator" and seat != boss:
                if not started:
                    continue  # do not record worker down yet, so it sends once started
                why = f"{seat}'s CLI ends on a model error and does no work: {line}."
                do = "Reassign its ticket (board reassign) or restart the seat."
                if not send(run, boss, secrets_hidden.hide(f"{why} {do}")):
                    continue  # not recorded, so the next pass tells it again
            record(run, "down", f"{seat}'s model keeps failing: {line}", for_seat=seat)
        elif not line and was[-1:] == ["down"]:
            record(run, "up", f"{seat}'s model answers again", for_seat=seat)


def _queued_ages(run: Path, seat: str, now_ts: float) -> list[float]:
    """Ages (seconds) of `seat`'s queued inbox messages, from `created_at` or file mtime."""
    ages: list[float] = []
    for p, m in inbox.messages(run, seat):
        if m.get("state") != "queued":
            continue
        dt = board.parse_ts(str(m.get("created_at") or ""))
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            ages.append(now_ts - dt.timestamp())
        else:
            try:
                ages.append(now_ts - p.stat().st_mtime)
            except OSError:
                continue
    return ages


def _queued_late(run: Path, seat: str, now_ts: float | None = None) -> bool:
    """Whether `seat` has any queued inbox message at least LATE seconds old outside cooldown."""
    now_ts = time.time() if now_ts is None else now_ts
    if inbox.in_cooldown(run, seat, now_ts):
        return False
    return any(age >= LATE for age in _queued_ages(run, seat, now_ts))


def _queued_seats(run: Path) -> list[str]:
    """Roster seats plus any extra inbox subdirectories."""
    seats = list(board.roster(run))
    seen = {inbox.safe_name(s) for s in seats}
    root = run / "inbox"
    if root.is_dir():
        for d in sorted(root.iterdir()):
            if d.is_dir() and d.name not in seen:
                seats.append(d.name)
                seen.add(d.name)
    return seats


def held_lead(run: Path) -> None:
    """Record when messages held or queued in the inbox for the lead pass LATE, once per spell,
    and when none remain (for Mac `downs.sql`). Like the lead's own `down`, this records even before `started`."""
    boss = lead(run)
    mine = store.store_for(run).run_id  # a team's Postgres holds every run's events
    events = [
        e
        for e in board.read_events(run)[0]
        if e["op"] in ("held_lead", "held_lead_clear") and board.ours(e, mine) and e.get("for_seat") == boss
    ]
    was = [e["op"] for e in events]
    now_ts = time.time()
    held = list((run / team.WHEN_IDLE / team.safe_name(boss)).glob("*.json"))
    held_late = False
    for p in held:
        try:
            if now_ts - p.stat().st_mtime >= LATE:
                held_late = True
                break
        except OSError:
            continue
    queued = [m for _, m in inbox.messages(run, boss) if m.get("state") == "queued"]
    queued_late = _queued_late(run, boss, now_ts)
    if (held_late or queued_late) and was[-1:] != ["held_lead"]:
        if held_late:
            text = (
                f"{boss} has messages held over {LATE // 60} minutes because a draft or open prompt blocks delivery; "
                f"open Rex on {boss} and submit or clear its prompt"
            )
        else:
            text = (
                f"{boss} has queued inbox messages unread over {LATE // 60} minutes "
                f"(likely blocked by a stuck background task or busy CLI); "
                f"check {boss}'s running tasks in Rex"
            )
        record(run, "held_lead", secrets_hidden.hide(text), for_seat=boss)
    elif not held and not queued and was[-1:] == ["held_lead"]:
        record(run, "held_lead_clear", f"{boss}'s held messages cleared", for_seat=boss)


def named(run: Path) -> dict[str, list[str]]:
    """Who the orchestrator's line of counts names: free seats, idle seats, quiet tickets, seats with a late
    message, tickets where the person's reply has no answer."""
    events, seats = board.read_events(run)[0], board.roster(run)
    at = datetime.now(UTC)
    tickets = board.with_assigned(board.fold(events), at)  # a seat just assigned one is busy with it
    holding = {t["seat"] for t in tickets.values() if t["state"] == "taken"}
    spare = [s for s, r in seats.items() if r.get("role") != "orchestrator" and s not in holding]
    free = [s for s in spare if assignable(run, s, tickets)]
    empty = [s for s in spare if idle(run, s, tickets)]
    if free or empty:  # read the panes once, and only when a seat could be named
        typable = ready(run)
        free, empty = [s for s in free if s in typable], [s for s in empty if s in typable]
    leads = {s for s, r in seats.items() if r.get("role") == "orchestrator"} or {"orchestrator"}  # who reads the line, not to be asked
    still = [t for t in tickets.values() if board.quiet(t, at) and t["seat"] not in leads]
    max_idle = board.quiet_min() * 60.0
    quiet = [f"{t['id']} ({t['seat']})" for t in still if not holds.running(run, {t["id"]}, max_idle_sec=max_idle)]  # its job says when it ends
    in_review = {t["id"]: t["owner"] for t in tickets.values() if t["state"] == "review" and t["owner"] and t["owner"] not in leads}
    stalled = [f"{tid} ({in_review[tid]})" for tid in holds.hung(run, set(in_review), max_idle)]
    lead_dirs = {team.safe_name(s) for s in leads}
    now_ts = time.time()
    late_seats = {
        p.parent.name
        for p in (run / team.WHEN_IDLE).glob("*/*.json")
        if p.parent.name not in lead_dirs and now_ts - p.stat().st_mtime >= LATE
    }
    for s in _queued_seats(run):
        if s not in leads and team.safe_name(s) not in lead_dirs and _queued_late(run, s, now_ts):
            late_seats.add(s)
    late = sorted(late_seats)
    owed = board.unanswered(run, tickets, events)
    return {"free": free, "idle": empty, "quiet": quiet, "late": late, "stalled": stalled, "owed": owed}


def written(who: dict[str, list[str]]) -> str:
    """The line of counts for `named`'s lists, or "" when each is empty."""
    free, empty, quiet, late, stalled = who["free"], who["idle"], who["quiet"], who["late"], who.get("stalled") or []
    owed = who.get("owed") or []
    parts = [
        f"{human.name()} replied and nobody answered: {', '.join(owed)}; answer with board comment or close it" if owed else "",
        f"{len(free)} free seat(s) with a ticket they may take: {', '.join(free)}; assign them" if free else "",
        f"{len(empty)} idle seat(s) with nothing on the board at their rung: {', '.join(empty)}; add their work "
        "from the tracker or split a ticket, or tell the user what it waits on" if empty else "",
        f"{len(quiet)} taken ticket(s) quiet for {board.quiet_min():g}+ minutes: {', '.join(quiet)}; ask what they wait on"
        if quiet else "",
        f"{len(stalled)} ticket(s) in review whose background job wrote nothing for {board.quiet_min():g}+ minutes: "
        f"{', '.join(stalled)}; look at the job" if stalled else "",
        f"messages held over {LATE // 60} minutes for {', '.join(late)}: check those seats" if late else "",
    ]  # fmt: skip
    return "; ".join(p for p in parts if p)


def counts(run: Path) -> str:
    """The orchestrator's line of counts, or "" when every count is zero."""
    return written(named(run))


def news(who: dict[str, list[str]], was: dict[str, list[str]]) -> bool:
    """Whether `who` names a seat or ticket `was` did not. A free seat turned idle is not news: it was named."""
    old = {k: set(was.get(k) or []) for k in who}
    old["idle"] |= old["free"]
    return any(set(v) - old[k] for k, v in who.items())


def offers(run: Path, free: list[str], tickets: dict[str, dict[str, Any]]) -> list[str]:
    """The ids of the ready tickets the `free` seats may take between them, by `board.first_free`'s rules.
    A PR that comes before new work (`board.before_take`) is not looked at: at worst one line goes early."""
    startable = [t for t in tickets.values() if board.ready(t, tickets) and not t["waits_on"] and not t["stop"]]
    return [t["id"] for t in startable if any(not board.above(run, s, t) for s in free)]


def shutting_down(run: Path) -> bool:
    """Whether a manual shutdown request is active for `run`."""
    locks = run / "locks"
    return locks.is_dir() and any(p.is_dir() for p in locks.glob("shutdown-*"))


def report(run: Path) -> bool:
    """Send the counts line to the lead only when it has `news` since this run's last `counted` event:
    35 of a lead's 136 turns began with a line, often one that only lost names (2026-12-22). A line with
    none is recorded, while the lead pane is busy too, so a seat that works and goes idle again is news.
    One with news waits until NAG after the last line sent when it names no late message and its free
    seats may take only tickets the last such line `offered`: a seat done with its work is no new offer.
    Silent before `orchestrator_started` and during manual shutdown. A line with news waits until the lead is idle. True while one
    waits to go: the lead's own turn-end nudge comes before its pane reads idle."""
    if shutting_down(run):
        return False
    events = board.read_events(run)[0]
    if not board.orchestrator_started(run, events):
        return False
    mine = store.store_for(run).run_id
    last = next((e for e in reversed(events) if e["op"] == "counted" and board.ours(e, mine)), {})
    who = named(run)
    line = written(who)
    if line == str(last.get("text") or ""):
        return False
    if not news(who, last.get("named") or {}):  # a row from before it held names has none: all are news
        record(run, "counted", line, named=who)
        return False
    sent = next((e for e in reversed(events) if e["op"] == "counted" and e.get("sent") and board.ours(e, mine)), None)
    offered = offers(run, who["free"], board.with_assigned(board.fold(events), datetime.now(UTC)))
    # a line that named no free seat holds no offer (`board.event` keeps no empty list), so the offers before it stand
    before = next((e["offered"] for e in reversed(events) if e["op"] == "counted" and e.get("offered") and board.ours(e, mine)), None)
    fresh = who["free"] and (before is None or set(offered) - set(before))
    if sent and not fresh and not who["late"] and since(sent["ts"]) < NAG:
        return True
    if not lead_busy(run) and send(run, lead(run), f"Minder counts: {line}."):
        record(run, "counted", line, named=who, offered=offered, sent=True)
        return False
    return True


def _held_files(run: Path) -> list[Path]:
    return list((run / team.WHEN_IDLE).glob("*/*.json"))


def _has_queued_takes(run: Path, now_ts: float | None = None) -> bool:
    try:
        roster = team.run_roster(run)
        term = team.terminal(roster)
    except (team.TeamError, pg.PgError, OSError, ValueError):
        return False
    if not isinstance(term, team.Rex):
        return False
    return any(
        not inbox.in_cooldown(run, a.tab, now_ts)
        and any(m.get("state") == "queued" for _, m in inbox.messages(run, a.tab))
        and (a.harness in team.TAKES or term.unhooked(a, run))
        for a in roster.agents
    )


def _cooldown_deadlines(run: Path, now_ts: float) -> list[float]:
    try:
        roster = team.run_roster(run)
        term = team.terminal(roster)
    except (team.TeamError, pg.PgError, OSError, ValueError):
        return []
    if not isinstance(term, team.Rex):
        return []
    out: list[float] = []
    for a in roster.agents:
        until = inbox.cooldown_until(run, a.tab)
        if until is None or until <= now_ts:
            continue
        if any(m.get("state") == "queued" for _, m in inbox.messages(run, a.tab)) and (
            a.harness in team.TAKES or term.unhooked(a, run)
        ):
            out.append(max(1.0, until - now_ts))
    return out


def _has_untold(run: Path, events: list[dict[str, Any]]) -> bool:
    seats = board.roster(run)
    boss = lead(run)
    return any(
        str(m["for_seat"]) in seats
        and (not m["told"] or (m["times"] > 1 and not m["lead"] and str(m["for_seat"]) != boss))
        for m in board.mistakes(run, events)
    )


def _has_running_hold(run: Path, events: list[dict[str, Any]]) -> bool:
    return any("running" in rules for rules in board.holds_now(run, events).values())


def next_wait(
    run: Path,
    events: list[dict[str, Any]],
    tickets: dict[str, dict[str, Any]],
    started: bool,
    nag_in: float,
    now: datetime | None = None,
    waiting: bool = False,
) -> float:
    """Seconds the minder may sleep before its next clock check, computed fresh from the record;
    `waiting`: a counts line `report` could not send yet."""
    at = now or datetime.now(UTC)
    now_ts = at.timestamp()
    deadlines: list[float] = [max(1.0, nag_in)]
    held = _held_files(run)
    if waiting or held or _has_queued_takes(run, now_ts) or _has_untold(run, events) or _has_running_hold(run, events):
        deadlines.append(float(EVERY))
    deadlines.extend(_cooldown_deadlines(run, now_ts))
    leads = {s for s, r in board.roster(run).items() if r.get("role") == "orchestrator"} or {"orchestrator"}
    lead_dirs = {team.safe_name(s) for s in leads}
    for seat in _queued_seats(run):
        if (started or seat in leads or team.safe_name(seat) in lead_dirs) and not inbox.in_cooldown(run, seat, now_ts):
            for age in _queued_ages(run, seat, now_ts):
                if age < LATE:
                    deadlines.append(max(1.0, LATE - age))
    if started:
        q_sec = board.quiet_min() * 60.0
        review_ids: set[str] = set()
        for t in tickets.values():
            if t["state"] == "review" and t["owner"] and t["owner"] not in leads:
                review_ids.add(t["id"])
            if t["state"] != "taken" or board.quiet(t, at):
                continue
            d = board.parse_ts(t["last"]["ts"])
            if d:
                deadlines.append(max(1.0, q_sec - (at - d).total_seconds()))
        if (hung_in := holds.next_hung_deadline(run, review_ids, q_sec, now_ts)) is not None:
            deadlines.append(hung_in)
        for p in held:
            try:
                age = now_ts - p.stat().st_mtime
            except OSError:
                continue
            if age < LATE:
                deadlines.append(max(1.0, LATE - age))
    return min(deadlines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="minder.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--run", required=True)
    p.add_argument("--once", action="store_true", help="read once and stop")
    args = p.parse_args(argv)
    run = Path(args.run).expanduser().resolve()
    if not run.is_dir():
        print(f"minder: run folder {run} is missing", file=sys.stderr)
        return 2
    os.environ.pop("GH_REPO", None)  # gh would read that repo's PRs, whichever folder it is asked in
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "minder.lock").open("a") as lock:
        for _ in range(10):  # team.py's minded() holds it for a moment: wait that out
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(0.02)
        else:
            print(f"{run.name}: already minded")
            return 0
        try:
            rfd, wfd = wake_fifo.open_fifo(run, "minder")
        except OSError as e:  # no pipe can be made here: sleep on the clock, up to EVERY
            complain(f"no wake pipe, sleeping up to {EVERY}s: {e}")
            rfd = wfd = None
        try:
            nagged = time.monotonic()
            first = True
            reasons: set[str] = set()
            while run.is_dir():
                if rfd is not None:
                    reasons |= wake_fifo.drain(rfd)  # drain before reading so mid-pass wakes queue for the next select
                due = time.monotonic() - nagged >= NAG
                timeout = float(EVERY)
                try:
                    if board.live_reading(run)[1]:
                        break
                    if not board.ended_marker(run).exists():
                        events = board.read_events(run)[0]
                        started = board.orchestrator_started(run, events)
                        woke = bool(reasons)
                        if due or woke:  # before waking a seat: a failing model is busy while retrying
                            down(run, started=started)
                        if first or woke or _held_files(run) or _has_queued_takes(run) or _has_untold(run, events):
                            tell(run)
                            deliver(run)
                            wake(run)
                        held_lead(run)
                        if due or woke or _has_running_hold(run, events):
                            nag(run, send_due=due, started=started)
                        waiting = report(run) if started else False
                        if due:
                            nagged = time.monotonic()
                        events = board.read_events(run)[0]
                        tickets = board.fold(events)
                        started = board.orchestrator_started(run, events)
                        nag_in = NAG - (time.monotonic() - nagged)
                        timeout = next_wait(run, events, tickets, started, nag_in, datetime.now(UTC), waiting)
                except (board.BoardError, board.Refused, pg.PgError, OSError, team.TeamError) as e:  # asked again at the next read
                    complain(str(e))
                first = False
                if args.once:
                    break
                if rfd is None:
                    time.sleep(min(timeout, float(EVERY)))
                    reasons = set()
                else:
                    reasons = wake_fifo.wait(rfd, timeout)
        finally:
            if rfd is not None:
                wake_fifo.close_fifo(rfd, wfd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
