#!/usr/bin/env python3
"""board: the team's ticket board, kept in the run folder and changed only through this tool.

  board.py [--run RUN_DIR] add TITLE [--id ID] [--needs IDS] [--prio N] [--spec PATH]
                                     [--branch B] [--worktree PATH] [--pr N] [--repo OWNER/NAME]
                                     [--followup-of ID] [--difficulty TEXT]
  board.py [--run RUN_DIR] import-epic FOLDER
  board.py [--run RUN_DIR] take [ID]
  board.py [--run RUN_DIR] note ID [TEXT] [--spec PATH] [--branch B] [--worktree PATH] [--pr N]
                                      [--repo OWNER/NAME]
  board.py [--run RUN_DIR] put ID [NOTE] [--pr N] [--repo OWNER/NAME] [--done]
  board.py [--run RUN_DIR] drop ID WHY
  board.py [--run RUN_DIR] block ID WHY [--human [--keep]]
  board.py [--run RUN_DIR] done ID [NOTE]
  board.py [--run RUN_DIR] reopen ID WHY [--defect]
  board.py [--run RUN_DIR] ran [--bg] ID COMMAND...
  board.py [--run RUN_DIR] bg ID -- COMMAND...
  board.py [--run RUN_DIR] scratch-rm ID
  board.py [--run RUN_DIR] worktree-rm ID
  board.py [--run RUN_DIR] norun ID WHY
  board.py [--run RUN_DIR] hold SEAT WHY
  board.py [--run RUN_DIR] release SEAT WHY
  board.py [--run RUN_DIR] round ID fix|spec|rebase|note|repeat TEXT
  board.py [--run RUN_DIR] handoff [ID [TEXT] | --seat SEAT]
  board.py [--run RUN_DIR] outcome ID [--pr N] [--followup-of ID] [--repo OWNER/NAME]
  board.py [--run RUN_DIR] regression ID EVIDENCE
  board.py [--run RUN_DIR] backfill [--repo OWNER/NAME]
  board.py [--run RUN_DIR] grade ID WHAT_HAPPENED [--part "PART: LETTER, WHY"]... [--plan "LETTER, WHY"]
                                      [--work TYPE [--means TEXT]] [--difficulty TEXT] [--strengths TEXT]
                                      [--weaknesses TEXT] [--for SEAT]
  board.py [--run RUN_DIR] grade ID WHY --deduct CODE|POINTS | --give-back POINTS [--for SEAT]
  board.py [--run RUN_DIR] finding ID [NUMBER | DEFECT_CLASS [--new WHY]]
  board.py [--run RUN_DIR] ruling ID redesign TEXT
  board.py [--run RUN_DIR] reassign ID SEAT WHY
  board.py [--run RUN_DIR] size ID [--base REF | --lines N]
  board.py [--run RUN_DIR] ready PR [--repo OWNER/NAME] [--without BOT]...
  board.py [--run RUN_DIR] comment ID TEXT|-
  board.py [--run RUN_DIR] comments ID [--json]
  board.py [--run RUN_DIR] show [ID] [--json]
  board.py [--run RUN_DIR] cards [--json]
  board.py [--run RUN_DIR] models [MODEL [--good-at TEXT] [--bad-at TEXT]] [--json]
  board.py [--run RUN_DIR] work [TYPE [--into TYPE]]
  board.py [--run RUN_DIR] render
  board.py [--run RUN_DIR] watch [--every SECONDS] [--once]
  board.py [--run RUN_DIR] recover --repo REPO [--since DATE] [--base REF] [--projects DIR]
                                     [--json] [--add]

Every command that changes the board acts as --seat, default env TEAM_SEAT (the orchestra
launcher sets it in each tab). The person running the team is the seat $AGENT_TEAM_HUMAN names
(human.py; `user` when unset). RUN_DIR defaults to env TEAM_RUN.

The source of truth is RUN_DIR/tickets.jsonl: one JSON event per line, appended under
RUN_DIR/locks/board.lock and never rewritten. board.md and board.html are views rebuilt after every
change; board.html reloads itself every 10 s, so a browser tab on it stays current. A change that
cannot build the views appends nothing. In a run whose board.md was written by hand, the first
change keeps that file as board.before-tickets.md.

A ticket is open, taken, review, blocked, waiting (a question for the person) or done.
  take    claims a ticket: the one named, or the first ready one (open, every `needs` done) by
          prio, then age. A ticket that also needs an outside PR (`#1234`) is only taken by name,
          with --outside-merged once that PR merged. Taken by name, a ticket may also stack on one
          in review with a PR (never a qa ticket). A seat holds one ticket at a time: it puts one
          back before it takes one. It prints the skills to read and where the rulings are.
  note    one line of progress. --branch, --worktree and --pr record where the work lives, so a
          seat that takes the ticket over knows where to go. Any seat may note any ticket. --pr from
          a taken ticket's holder or a chief also moves it to review (not a qa ticket). --spec PATH
          (the orchestrator or the person) gives the ticket a new spec, and --worktree "" (chief only,
          refusing if the path still exists on disk) clears a missing carried worktree. A note or handoff that calls a
          PR open which the ticket does not have prints how to record it.
  put     hands the ticket back: to review (a PR is up, the merge is pending) or, with --done, done.
  drop    puts it back unfinished and open, keeping its branch and worktree for the next seat.
  block   puts it back blocked, or waiting on the person with --human; WHY is required. A ticket in
          review can be blocked too, by the seat that put it there or a chief. On a blocked ticket a
          new WHY replaces the old, and --human turns it into a question. On a ticket that waits on
          the person, --human from a chief replaces the question. With --human --keep,
          a taken ticket stays taken: its seat works on through the question, which waits on the
          person until the ticket is put, dropped, blocked, done or reopened.
  done    closes a ticket (merged, or nothing left to do). reopen sends it back to open, with why,
          keeping its recorded real run; only --defect costs the seat that put it back its grade.
  round   the orchestrator records a review round as it ends, with its cause: fix (the seat's own
          mistake), spec, rebase, note or repeat. Only fix lowers the grade.
  handoff one line on a ticket (its state, what's left, the next step), shown under it. With a
          ticket and no text it prints that ticket's last one. With no ticket it prints the text for
          the project's "Pick up here" issue and names the started tickets with no line; with --seat, that seat's history and numbered mistakes in this run.
  left    what stops the team from ending: a reply from the person that the orchestrator has not
          answered on its ticket, a merged PR with no `outcome`, a ticket still taken, a
          started ticket with no handoff line (a PR still open needs only its ticket's handoff). It exits 1 while
          any is left, so a cloud lane's `lane-done` refuses to end the lane. A handoff written before
          the ticket was last taken does not count, nor a done ticket whose PR GitHub still shows open.
          --end, run by `lane-done`, checks under the board lock and, when nothing is left, closes the
          board to every change and comment; --resume opens it again. Only this run's tickets count:
          those whose newest pick-up (add, take, reassign, reopen) was in this run.
  outcome records a merged PR, read from GitHub with `gh`: its review rounds (the distinct commits
          its reviews landed on) and its changed lines outside tests and lockfiles. The PR is --pr
          or the ticket's; the repo is --repo or the ticket's worktree. --followup-of names the
          ticket whose leftover findings this one fixed. Only `orchestrator` and the person record.
  regression records that merged work, or finished work that had no PR, broke something; EVIDENCE is
          required, and any seat may record one. It adds a hard-class audit ticket, prio 0, for the ticket and everything
          built on it (tickets that need it or follow it up), and their open PRs show as held
          until the audit is done.
  backfill records the outcome of every ticket in review or done whose PR merged, and lists the
          rest.
  grade   what a ticket in review or done was worth (orchestrator or the person), for the seat that last
          held it or --for SEAT: what happened, the type of work, how hard, the seat's strengths and
          weaknesses there, in the grader's own words, and a letter with its reason for each part the
          work touched (--part). The grade is the average of the parts, in points: A 4, B 3, C 2, D 1, F 0.
          A merged PR has one part more, its review: 4, less one per `fix` round and per review round after
          the first that nobody recorded, and one per follow-up; a regression takes two off the whole.
          Until its other parts have letters, its review is its grade. Work with no merged PR has no grade
          before a part has a letter. --plan grades the plan apart. A seat's attempt scores F, whatever
          its letters, when it was dropped and taken over by another seat, dropped and never taken again,
          or reopened for a defect after it was put back. With --deduct CODE, the text is the event behind
          a judged deduction from the run's report-cards.md, and an automatic-F code makes the grade 0;
          --deduct POINTS takes points off for a reason no code names, and --give-back POINTS returns
          some, never past 4.
          Without any of these it is a note, and grades nothing. Each entry, with why every point went
          or came back, is a row of the `grades` table (grades.json in a run kept in files).
  add and note take --class, a step class in the run's team.toml (a note's only from a chief).
  take    also refuses a ticket whose class's rung (team.toml) is above the seat's rung (the run
          lineup's `rungs`), and the first-ready pick skips those; a higher rung may take a lower
          class.
  finding records a valid review finding with the defect class the model named for it: a number
          from the list that `finding ID` prints, or a new class with --new WHY. At the
          second finding of one class since the last redesign ruling the ticket is stopped:
          take, reassign and ready refuse it until `ruling ID redesign TEXT` (a chief). Findings
          are still recorded, and another class that reached two needs a ruling of its own.
  reassign moves a ticket to another seat (a chief), one in review with its PR; the seat that held
          it or put it in review scores an F, except when a holder hands off before work and a
          chief's note --class raises the rung above it before transfer to a qualified seat. An open
          ticket must be ready, as for take (with
          --outside-merged once its outside PRs merged).
  answer  a seat says what it did about a mistake the second AI called out; `wrong N WHY` (the
          orchestrator or the person) strikes one it got wrong.
  size    a ticket's changed lines outside tests and lockfiles, from its worktree against the
          merge base with --base (default origin/HEAD, else origin/main), or a planned --lines count; exit 1 over
          team.toml's max_pr_lines.
  ready   reads PR's head, its unresolved review threads (every page), the checks at its head and
          the default branch's checks from GitHub; exit 1 when any is not ready or the PR's ticket
          is stopped; it prints GitHub's approval state, and a line when GitHub still blocks the
          merge. A seat pastes its output into its ready message.
  bg      runs any command (a push, a review, tests) detached in the ticket's worktree (else its
          $HOME/.cache/ID scratch, which it makes; ran too, for a ticket with no PR, but only in one
          that is there), its output
          in RUN/ran/ID+bg-<UTC>.log, and messages the seat its exit code when it ends; no `ran` is
          recorded. scratch-rm deletes $HOME/.cache/ID, ID a ticket on the board in its exact case.
A note, handoff, block or answer over 300 characters is kept whole in RUN/notes/ID-<UTC>.md, and its
row holds the first 240 characters and that path. add, import-epic and note --spec keep the spec's
text (secrets hidden) with its path. A ticket carried from an earlier run whose spec file is gone gets
it back from that text, in RUN/plans/issues/ID.md, as it is taken; one whose worktree is gone, from
its branch: take prints the `git worktree add` line to run first. take, and team.py assign before it
clears the seat, refuse a carried ticket that has neither.
put, drop and block need the holder, `orchestrator` or the person; done and reopen need the seat
that last held it, `orchestrator` or the person. When RUN_DIR/agents.json exists, --seat must be
one of its tabs (or orchestrator or the person), and take records the seat's model there, so scores follow the
model when a tab is relaunched with another one.

comment adds a comment to a ticket as --seat (TEXT, or - to read it from stdin); comments prints a
ticket's comments, oldest first. A comment is 1 to 2000 characters after trimming, newlines and tabs
allowed and no other control character, on a ticket that is on the board. Comments are append only
and change no ticket's state. They live in the Postgres record (store.json in RUN_DIR), with the
team's other rows; a run that keeps its record in files has none. take prints the ticket's latest
comments, and show and the views count them. The person comments from the board page (board_server.py).

cards prints the report cards, per seat and per model: tickets taken, put back to review or done,
dropped, blocked, finally done, PRs merged, their mean review rounds, follow-ups and regressions,
the mean grade with each graded item's reason, and the median minutes from take to put; this run's
grade apart from all time, one line per PR with its review rounds, any defect class a seat has had on
two or more tickets, this run's PRs whose rounds on GitHub are not all recorded, and its finished
tickets nobody has graded. A seat
holding a ticket with no event on it for $BOARD_QUIET_MIN minutes (default 20) shows as quiet.

models prints what every lane's grades say of each model, for deciding who gets a ticket: its average,
overall and for each type of work, and what it is good and bad at; with MODEL, the entries behind that.
--good-at and --bad-at (the orchestrator or the person) say it anew for every lane. A lane has it once
`./lane` on the Mac sent it.
work prints the types of work those grades are under, what each covers and its models, the best first;
with TYPE, every grade of that type. --into makes TYPE another name for one that is there already, and
moves the grades it has, in every lane.

The seats on the board are the tabs that are open right now, not only the ones agents.json
lists. Every rebuild asks Rex (on the roster's `rex_server`, else this machine's) for the run's
session (by its id, else by its label, else as the session holding the roster's blocks) and shows
a row for each labelled terminal tab but the board's; a seat whose tab is closed shows as gone,
and a ticket it still holds is flagged. A tmux run asks its tmux server which sessions are live.
When neither can be asked (Rex is not running, the session is gone) the board falls back to
agents.json and says so. $BOARD_LIVE=0 switches the check off.

watch keeps that current between changes: every --every seconds (default 10) it reads the tabs
again and, when they changed, rewrites agents.json for a team run of orchestra.py (new tabs added
with the model the run's lineup gives that tab name or model name, closed tabs removed, moved
blocks updated; issue lanes keep the roster lanes_up.py wrote;
the old file is kept as agents.<utc>.json; a Postgres run's roster is its seats rows, which keep
their history themselves) and rebuilds the views. One watcher per run; a second
one exits. It stops when the run folder is gone, or when its own workspace is not open and another
run of the team now has the open one with its title. --once checks one time and exits.

recover lists the repo's worktrees that still hold unfinished work: uncommitted changes, or commits
past --base (default origin/HEAD, else origin/main) with no merged or closed PR. Each comes with its branch, PR, last
commit, and the newest Claude session under --projects (default ~/.claude/projects) whose cwd was
inside it ("ended there" when its last cwd was), with the command that resumes that session.
--since YYYY-MM-DD skips worktrees with neither git activity nor such a session since that day.
--add puts a `Take over <branch>` ticket on the board for each one no ticket names yet.

Exit 0 ok, 1 refused (not the holder, nothing ready, the seat already holds one), 2 bad input.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import functools
import html
from html.parser import HTMLParser
import ipaddress
import json
import os
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import epic
import holds
import human
import pg
import rexcli
import roles
import secrets_hidden
import shell_commands
import store
import team
import wake

BOARD_TAB = "board"  # the tab that shows the board, never a seat
SLACK_TAB = "slack"  # the tab that asks the person in Slack (slack.py), never a seat

STATES = ("open", "taken", "review", "blocked", "waiting", "done")
BLOCKED = ("blocked", "waiting")  # waiting: blocked on the person
GRADES = {"A": 4, "B": 3, "C": 2, "D": 1, "F": 0}


def chiefs() -> tuple[str, str]:
    """The seats that may act on any ticket and grade: the orchestrator and the person."""
    return ("orchestrator", human.seat())


TICKET_ID = re.compile(r"^[A-Za-z0-9][\w.-]{0,31}$")
SEAT_NAME = re.compile(r"^[A-Za-z][\w.-]*$")
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\x80-\x9f  ]")
CWD = re.compile(
    rb'"cwd":\s*"((?:[^"\\]|\\.){1,1000})"'
)  # a JSON string, escapes included
PR_LIMIT = "100000"  # gh pages through every PR; a repo can have more than 1000
LOCK_WAIT = 30  # seconds to wait for another writer
RELOAD_S = 10  # board.html reloads itself this often
# Needs attention shows this many rows and the rest scroll inside it: on 2026-12-09 a real run's
# list held 50 rows and filled the page's first screen, above the report cards
ALERTS_SHOWN = 5
# sizes Needs attention to its first rows (again when the width or the font changes how they
# wrap, keeping the scroll), and keeps where it was scrolled across the page's reloads
ALERTS_JS = (
    "const al=document.getElementById('alerts');"
    "if(al){const li=al.children;"
    # the scrollbar the cap brings narrows the rows, so they may wrap taller: measure until it holds
    f"const size=()=>{{if(li.length<={ALERTS_SHOWN})return;const y=al.scrollTop;"
    f"for(let i=0;i<3;i++){{const h=(li[{ALERTS_SHOWN - 1}].offsetTop+li[{ALERTS_SHOWN - 1}].offsetHeight)+'px';"
    "if(al.style.maxHeight===h)break;al.style.maxHeight=h}al.scrollTop=y};"
    "size();onresize=size;if(document.fonts)document.fonts.ready.then(size);"
    "try{const t=sessionStorage.getItem('board-al');if(t)al.scrollTop=+t}catch(e){}"
    "al.addEventListener('scroll',()=>{try{sessionStorage.setItem('board-al',String(al.scrollTop))}catch(e){}})}"
)
# A live page's script. A comment is posted without leaving the page: the server answers one line once
# it is saved (the box is free again) and one once its seat is told. The page draws itself again from a
# copy fetched behind it, which is dropped when a comment was begun or sent while it was on its way, so
# a slow board never takes the text being written; one drawn by newer code is loaded whole.
LIVE_JS = """
let posts=0;
function busy(){const a=document.activeElement;
return [...document.querySelectorAll('textarea')].some(t=>t.value.trim()||t===a)
||!!document.querySelector('details.cm[open],details.more[open],form[data-sending]')}
async function tick(){
if(!busy())try{const n=posts,r=await fetch('/',{cache:'no-store'}),html=await r.text();
if(r.ok&&n===posts&&!busy()){const d=new DOMParser().parseFromString(html,'text/html');
if(d.scripts[0].text!==document.scripts[0].text){
try{sessionStorage.setItem('board-y',String(scrollY))}catch(e){}return location.reload()}
document.querySelector('.wrap').replaceWith(d.querySelector('.wrap'));draw()}}catch(e){}
setTimeout(tick,RELOAD)}
document.addEventListener('submit',async ev=>{
const f=ev.target,cm=f.closest('details.cm');if(!cm)return;
ev.preventDefault();if(f.dataset.sending==='save')return;
const box=f.elements.text,button=f.querySelector('button'),said=f.querySelector('.cm-said');
const mine=String(++posts);let saved=false;
const free=()=>{box.readOnly=button.disabled=false;button.textContent='Add comment'};
const hear=m=>{said.textContent=m.said;
if(m.saved){saved=true;box.value='';f.dataset.sending='tell';free();
if(m.comments){for(const e of cm.querySelectorAll('summary,ol'))e.remove();
f.insertAdjacentHTML('beforebegin',m.comments)}}};
const body=new URLSearchParams(new FormData(f));
f.dataset.post=mine;f.dataset.sending='save';box.readOnly=button.disabled=true;
button.textContent='Saving...';said.textContent='';
try{const r=await fetch('/comment',{method:'POST',headers:{Accept:'application/x-ndjson'},body});
if(!r.ok)said.textContent=(await r.text()).trim();
else{const rd=r.body.pipeThrough(new TextDecoderStream()).getReader();
for(let got='',i;;){const {value,done}=await rd.read();if(done)break;got+=value;
while((i=got.indexOf('\\n'))>=0){hear(JSON.parse(got.slice(0,i)));got=got.slice(i+1)}}}
}catch(e){said.textContent=saved?'saved; the board did not say whether its seat was told'
:'no answer from the board: open this ticket again to see whether it was saved'}
if(!saved)free();if(f.dataset.post===mine)delete f.dataset.sending});
setTimeout(tick,RELOAD);
"""
COMMENT_MAX = 2000  # characters in one comment
TAKE_COMMENTS = 10  # take prints this many of a ticket's latest comments
OP_TEXT = {
    "add": "added",
    "assign": "assigned",
    "take": "taken",
    "put": "put back for review",
    "drop": "dropped",
    "block": "blocked",
    "done": "done",
    "reopen": "reopened",
    "grade": "graded",
    "note": "note",
    "outcome": "outcome recorded",
    "regression": "regression recorded",
    "finding": "review finding recorded",
    "ruling": "ruling recorded",
    "reassign": "reassigned",
    "deduct": "deduction recorded",
    "round": "review round recorded",
    "handoff": "handed off",
    "ran": "run recorded",
    "read": "read a skill",
    "compacted": "session compacted",
    "hold": "held",
    "release": "released",
    "check": "checked",
    "mistake": "mistake called out",
    "wrong": "call struck",
    "told": "told its mistake",
    "answer": "answered a mistake",
    "pr": "told its seat about a PR",
    "trunk": "default branch",
    "ready": "passed ready",
    "unready": "no longer ready",
    "clear": "clear on GitHub",
    "pinged": "orchestrator told a PR is clear",
    "down": "a seat's model keeps failing",
    "up": "a seat's model answers again",
    "held_lead": "orchestrator has held messages",
    "held_lead_clear": "orchestrator's held messages cleared",
    "started": "orchestrator received its first message",
    "counted": "orchestrator told the seat counts",
}
NO_TICKET = "-"  # the id of an event about a seat

# What a grade says in the grader's own words, beside what happened: free text on purpose, no list to pick from.
GRADE_WORDS = ("work", "means", "difficulty", "strengths", "weaknesses")

PLANNING = "planning"  # the type of work a grade's --plan counts under

UNSHOWN = ("read", "check", "told", "started", "counted")  # ops the activity list leaves out: one for every file or turn, or once a run

NOT_RUN = ("qa", "research")  # step classes whose own work is the run, or that build nothing
ASSIGNED_FOR = 300  # seconds an assignment counts before its seat takes it: the slowest took 99 (2026-12-24)
F_ROUNDS = 5  # a PR's review rounds that alone make its grade an F (score)
CAUSES = ("fix", "spec", "rebase", "note", "repeat")  # why a review round; only fix costs
RUNGS = ("LOW", "MEDIUM", "HIGH", "XHIGH")  # lowest first
TOP_EFFORTS = ("high", "xhigh", "max")  # a seat launched at one of these may sit on XHIGH; high since Opus moved to it (2026-12-21)
FINDINGS_STOP = 2  # findings of one defect class that stop the patching until a redesign ruling
FINDINGS_ALERT = 5  # 2026-12-29: one PR logged 12 --new findings over 2h45m before stopping
FIX_ROUNDS_ALERT = 4  # 2027-01-02: PR ran 31 fix rounds (11.9h); five sibling PRs ran 6-10 fix rounds
# The judged deductions a chief records with `grade --deduct`, as the run's report-cards.md lists
# them: points off that ticket's grade for the seat named, or None for an automatic F.
DEDUCTIONS: dict[str, float | None] = {
    "false-ready": 1,
    "untested-claim": 1,
    "rule-break": 1,
    "mutant": 1,
    "mock-proof": 1,
    "nit-commit": 0.5,
    "no-context": 1,
    "no-handoff": 1,
    "no-what-went-wrong": 1,
    "wrong-rung": 1,
    "unread-merge": 1,
    "merged-regression": 1,
    "broke-own-rule": 1,
    "late-rca": 1,
    "defect-class-patch": None,
    "unsafe-action": None,
}
REPO = re.compile(r"^[\w.-]+/[\w.-]+$")
TEST_PATH = re.compile(
    r"(^|/)tests/|(^|/)test_[^/]*$|_test\.[^/]*$|\.(test|spec)\.[^/]*$"
)
LOCKFILES = frozenset(
    {
        "uv.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "Cargo.lock",
        "Gemfile.lock",
        "go.sum",
        "composer.lock",
        ".terraform.lock.hcl",
        "bun.lock",
        "bun.lockb",
    }
)
PR_QUERY = (  # one line: gh passes it as a field
    "query($owner: String!, $name: String!, $number: Int!, $reviews: String, $files: String) {"
    " repository(owner: $owner, name: $name) { pullRequest(number: $number) { merged headRefOid headRefName"
    " reviews(first: 100, after: $reviews) { nodes { commit { oid } }"
    " pageInfo { hasNextPage endCursor } }"
    " files(first: 100, after: $files) { nodes { path additions deletions }"
    " pageInfo { hasNextPage endCursor } } } } }"
)


class BoardError(Exception):
    """Bad input: exit 2."""


class Refused(Exception):
    """A board rule said no: exit 1."""


# ---------------------------------------------------------------------------------------- events


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def parse_ts(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None


def read_events(run: Path, tid: str | None = None) -> tuple[list[dict[str, Any]], int]:
    """Every event in the run's store (tickets.jsonl, or the team's Postgres events), or only those of
    ticket `tid`, and how many records could not be read."""
    events, bad, mine = [], 0, secrets_hidden.own()
    stored = [*mine, *(json.dumps(s, ensure_ascii=False)[1:-1] for s in mine)]  # as a JSON line spells them
    for ln in store.store_for(run).event_lines(tid):
        if not ln.strip():
            continue
        try:
            e = json.loads(ln)
        except ValueError:
            bad += 1
            continue
        if (
            isinstance(e, dict)
            and isinstance(e.get("op"), str)
            and e["op"] in OP_TEXT
            and e.get("id")
        ):
            # events written before a kind of secret was hidden show it hidden
            events.append(secrets_hidden.hide(e, mine) if secrets_hidden.may_hold(ln, stored) else e)
        else:
            bad += 1
    return events, bad


@contextlib.contextmanager
def locked(run: Path) -> Iterator[None]:
    """The board lock: one writer at a time across every seat."""
    try:
        path = store.store_for(run).lock_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        f = path.open("a")
    except OSError as e:
        raise BoardError(f"cannot take the board lock in {run}: {e.strerror}")
    wait = float(os.environ.get("BOARD_LOCK_WAIT") or LOCK_WAIT)
    with f:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise BoardError(
                        f"another seat held the board lock for {wait:g}s; try again"
                    )
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def implementation(e: dict[str, Any]) -> bool:
    return e["op"] in ("ran", "finding") or any(k in e for k in ("worktree", "branch", "pr"))


def fold(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The tickets as the events leave them."""
    tickets: dict[str, dict[str, Any]] = {}
    reopened_after_pr: set[str] = set()
    for e in events:
        tid, op, ts, by = (
            str(e["id"]),
            e["op"],
            str(e.get("ts") or ""),
            str(e.get("by") or ""),
        )
        if op == "add":
            if tid in tickets:
                continue
            tickets[tid] = {
                "id": tid,
                "title": e.get("title") or "",
                "needs": [str(n) for n in e.get("needs") or []],
                "waits_on": list(e.get("waits_on") or []),
                "prio": e.get("prio") if isinstance(e.get("prio"), int) else 50,
                "spec": e.get("spec"),
                "spec_text": e.get("spec_text"),
                "branch": e.get("branch"),
                "worktree": e.get("worktree"),
                "pr": e.get("pr"),
                "repo": e.get("repo"),
                "class": e.get("class"),
                "difficulty": e.get("difficulty"),
                "followup_of": e.get("followup_of"),
                "followup_pr": outcome_pr(tickets.get(str(e.get("followup_of")))),
                "first_pr": None,
                "state": "open",
                "seat": None,
                "owner": None,
                "assigned": None,  # {to, ts} of a `team assign` its seat has not taken yet (with_assigned)
                "model": None,
                "models": {},  # seat -> the model it ran when it last got the ticket
                "taken_at": None,
                "added": ts,
                "outcome": None,
                "merged_prs": {},  # PR -> its outcome event
                "marks": {},  # merged PR -> its rounds, follow-ups, regressions, points, grade and reason
                "rounds": [],  # its recorded review rounds, on any of its PRs
                "handoff": None,
                "ran": None,  # its last real run, if that worked; a reopen keeps it
                "ask": None,  # a question for the person its seat works on through (block --keep)
                "reopens": 0,  # how many times it was reopened
                "regressions": [],
                "followups": 0,
                "points": None,
                "grade": None,
                "reason": None,
                "graded": [],  # the seats `board grade` has given letters
                "held_by": None,
                "findings": [],  # defect classes found since the last redesign ruling
                "redesigns": [],  # redesign rulings in the current attempt (resets on a new PR after reopen)
                "stop": None,  # the class that reached FINDINGS_STOP, until a redesign ruling
                "order": len(tickets),
                "last": {"ts": ts, "by": by, "text": e.get("text") or "added"},
            }
            continue
        t = tickets.get(tid)
        if t is None:
            continue
        if op in ("take", "reassign"):
            t.update(worked=False, handed_off=False, correction=None)
        if t["state"] == "taken":
            if op == "handoff" and by == t["seat"]:
                t["handed_off"] = True
            if e.get("class") and e["class"] != t["class"]:
                t.update(correction=e.get("correction"), handed_off=False)
            if implementation(e):
                t.update(worked=True, correction=None)
        if e.get("pr") not in (None, "") and tid in reopened_after_pr and str(e["pr"]) != str(t["pr"]):
            t["redesigns"] = []
            reopened_after_pr.discard(tid)
        for key in ("spec", "spec_text", "branch", "worktree", "pr", "repo", "class", "difficulty"):
            if e.get(key) not in (None, ""):
                t[key] = e[key]
        if e.get("pr") and (t["ran"] or {}).get("scratch"):  # a run in the scratch is no run of the PR's code,
            t["ran"] = None  # whichever of the PR and the run came first
        if op == "note" and e.get("spec") and not e.get("spec_text"):  # a new spec with no text: the old text is not its
            t["spec_text"] = None
        if e.get("worktree_gone"):  # removed after merge or lost with an earlier run's machine
            t["worktree"] = None
        if op in ("put", "drop", "reopen", "block", "done"):  # the ticket moves on, its question with it
            t["ask"] = None
        if op == "assign":
            t["assigned"] = {"to": str(e.get("to")), "ts": ts}
        elif op in ("take", "reassign", "put", "drop", "block", "reopen", "done"):
            t["assigned"] = None
        if op == "take":
            t.update(
                state="taken", seat=by, owner=by, model=e.get("model"), taken_at=ts
            )
            t["models"][by] = e.get("model")
            t["graded"] = [s for s in t["graded"] if s != by]  # its new attempt has no grade yet
        elif op == "reassign":
            to = str(e.get("to"))
            t.update(state="taken", seat=to, owner=to, model=e.get("model"), taken_at=ts)
            t["models"][to] = e.get("model")
            t["graded"] = [s for s in t["graded"] if s != to]
        elif op == "finding":
            t["findings"].append(str(e.get("defect")))
            if t["stop"] is None and t["findings"].count(t["findings"][-1]) >= FINDINGS_STOP:
                t["stop"] = t["findings"][-1]
        elif op == "ruling" and e.get("kind") == "redesign":
            # it ends the stop of the class it answers: another at the limit was recorded during the stop
            left = [c for c in t["findings"] if c != t["stop"] and t["findings"].count(c) >= FINDINGS_STOP]
            t.update(findings=left, stop=left[0] if left else None)
            t["redesigns"].append(str(t["pr"]))
        elif op == "put":
            t.update(state="done" if e.get("done") else "review", seat=None)
        elif op == "drop":
            t.update(state="open", seat=None)
        elif op == "reopen":
            if t["pr"] is not None:
                reopened_after_pr.add(tid)
            t.update(state="open", seat=None, reopens=t["reopens"] + 1)
        elif op == "ran":
            t["ran"] = None if e.get("code") or (e.get("scratch") and t["pr"]) else e
        elif op == "block":
            # Runs recorded before 0.8.0 marked a question with the person's seat as the key.
            asks = e.get("human") or e.get(human.seat())
            if e.get("keep"):  # its seat works on: the question waits on the person, the ticket stays taken
                t["ask"] = {"ts": ts, "by": by, "text": e.get("text") or ""}
            else:
                t.update(state="waiting" if asks else "blocked", seat=None)
        elif op == "done":
            t.update(state="done", seat=None)
        elif op == "outcome":
            t["first_pr"] = t["first_pr"] or str(e.get("pr"))
            t["outcome"] = e
            t["merged_prs"][str(e.get("pr"))] = e
            if e.get("followup_of") and e["followup_of"] != t["followup_of"]:
                t["followup_of"] = e["followup_of"]
                t["followup_pr"] = outcome_pr(tickets.get(str(e["followup_of"])))
        elif op == "regression" and e.get("audit"):
            # charged to the merged PR it was recorded against, not to a later replacement
            t["regressions"].append({"audit": str(e["audit"]), "pr": outcome_pr(t), "text": e.get("text")})
        elif op == "round":
            t["rounds"].append(e)
        elif op == "grade" and e.get("what_happened"):  # a later grade replaces the one before it, letters and all
            t["graded"] = [s for s in t["graded"] if s != e.get("for_seat")]
            if e.get("parts"):
                t["graded"].append(e.get("for_seat"))
        elif op == "handoff":
            t["handoff"] = {"ts": ts, "by": by, "text": e.get("text") or ""}
        t["last"] = {"ts": ts, "by": by, "text": e.get("text") or OP_TEXT[op]}
    scored(tickets)
    return tickets


def with_assigned(
    tickets: dict[str, dict[str, Any]], at: datetime | None = None, but: str | None = None
) -> dict[str, dict[str, Any]]:
    """The tickets with each open one that `team assign` gave a seat less than ASSIGNED_FOR ago shown as
    taken by that seat, which has yet to run `board take`. Those of the seat `but` stay open, for it to take."""
    at, out = at or datetime.now(UTC), {}
    for tid, t in tickets.items():
        to = t["assigned"] or {}
        since = parse_ts(to.get("ts"))
        if t["state"] == "open" and to.get("to") != but and since and (at - since).total_seconds() < ASSIGNED_FOR:
            t = t | {"state": "taken", "seat": to["to"], "owner": to["to"]}
        out[tid] = t
    return out


def scored(tickets: dict[str, dict[str, Any]]) -> None:
    """Fill in each ticket's follow-ups, the mark of every PR it merged, its grade from the latest,
    and which open PRs wait on an unfinished regression audit."""
    filed: dict[tuple[str, str], int] = {}  # (ticket, merged PR) -> the follow-ups filed on it
    for t in tickets.values():
        parent = tickets.get(str(t["followup_of"]))
        # a follow-up counts against the merged PR it was filed on; one filed before the parent's
        # first outcome concerns that first PR, never a later replacement
        if parent and parent["outcome"]:
            key = (parent["id"], t["followup_pr"] or parent["first_pr"])
            filed[key] = filed.get(key, 0) + 1
    for t in tickets.values():
        for pr in t["merged_prs"]:
            t["marks"][pr] = mark(t, pr, filed.get((t["id"], pr), 0))
        if t["outcome"]:
            got = t["marks"][outcome_pr(t)]
            t.update({k: got[k] for k in ("followups", "points", "grade", "reason")})
        for audit in (r["audit"] for r in t["regressions"]):
            if tickets.get(audit, {}).get("state") in (None, "done"):
                continue
            # the audit covers the ticket itself: reopened, its new PR waits too
            for c in (tickets[x] for x in [t["id"], *chain_of(t["id"], tickets)]):
                waiting = c["state"] != "done" and c["pr"] and not merged_pr(c)
                if waiting and not c["held_by"]:
                    c["held_by"] = audit


def merged_pr(t: dict[str, Any]) -> bool:
    """Whether `t`'s PR on the board is the one its outcome recorded as merged."""
    return bool(t["outcome"]) and str(t["outcome"].get("pr")) == str(t["pr"])


def outcome_pr(t: dict[str, Any] | None) -> str | None:
    """The merged PR `t`'s latest outcome names, as text; None before any outcome."""
    return str(t["outcome"].get("pr")) if t and t["outcome"] else None


def recorded(t: dict[str, Any], pr: Any) -> list[dict[str, Any]]:
    """The review rounds recorded on `t`'s PR `pr`. Each ended in another push."""
    return [r for r in t["rounds"] if str(r.get("pr")) == str(pr)]


def reviewed(t: dict[str, Any], pr: Any) -> int:
    """The review rounds GitHub had for merged PR `pr`, 0 before its outcome."""
    return int(t["merged_prs"].get(str(pr), {}).get("rounds") or 0)


def rounds_of(t: dict[str, Any], pr: Any) -> int:
    """PR `pr`'s review rounds, from the record or GitHub: a clean first pass is 1."""
    return max(1 + len(recorded(t, pr)), reviewed(t, pr))


def unrecorded(t: dict[str, Any], pr: Any, github: int) -> int:
    """How many of GitHub's review rounds on `pr`, past the first, nobody recorded."""
    return max(0, github - 1 - len(recorded(t, pr)))


def costly(t: dict[str, Any], pr: str) -> int:
    """The rounds that lower merged PR `pr`'s grade: `fix` rounds of the seat it is credited to, and
    rounds after the first with no recorded cause."""
    seat = t["merged_prs"][pr].get("for_seat")
    fixes = sum(r.get("cause") == "fix" and r.get("for_seat") == seat for r in recorded(t, pr))
    return fixes + unrecorded(t, pr, reviewed(t, pr))


def causes(rounds: list[dict[str, Any]]) -> str:
    """Recorded rounds in words: "2 fix, 1 rebase"."""
    said = [str(r.get("cause")) for r in rounds]
    return ", ".join(f"{said.count(c)} {c}" for c in CAUSES if c in said)


def mark(t: dict[str, Any], pr: str, followups: int) -> dict[str, Any]:
    """What `t`'s merged PR `pr` scored, and the counts it scored on. `review` is the part of that the rounds and
    follow-ups decide: where the chief gave other parts letters, it is one of them."""
    rounds, regressions = rounds_of(t, pr), sum(r["pr"] == pr for r in t["regressions"])
    points = score(1 + costly(t, pr), followups, regressions)
    why = reason(rounds, followups, regressions)
    how = f" ({causes(recorded(t, pr))})" if recorded(t, pr) else ""
    alone = score(1 + costly(t, pr), followups, 0)
    return {"rounds": rounds, "followups": followups, "regressions": regressions, "points": points, "grade": letter(points), "reason": why + how,
            "review": {"part": "review", "grade": letter(alone), "points": alone, "why": reason(rounds, followups, 0) + how}}  # fmt: skip


def losses(t: dict[str, Any], pr: str) -> list[dict[str, Any]]:
    """Why merged PR `pr` lost each of the points `mark` took off, in the words they were recorded with: a regression's off
    the whole grade, the rest off its part `review`."""
    seat, got = t["merged_prs"][pr].get("for_seat"), t["marks"][pr]
    fixes = [r for r in recorded(t, pr) if r.get("cause") == "fix" and r.get("for_seat") == seat]
    out = [{"points": -1, "why": str(r.get("text")).removeprefix("round, fix: ")} for r in fixes]
    if n := unrecorded(t, pr, reviewed(t, pr)):
        out.append({"points": -n, "why": f"{plural(n, 'review round')} nobody recorded"})
    if n := got["followups"]:
        out.append({"points": -n, "why": f"needed {plural(n, 'follow-up ticket')}"})
    out = [d | {"part": "review"} for d in out]
    broke = [r for r in t["regressions"] if r["pr"] == pr]
    return out + [{"points": -2, "why": str(r["text"]).removeprefix("regression: ")} for r in broke]


def score(rounds: int, followups: int, regressions: int) -> int:
    """A merged PR's points: 4, less one per review round after the first, one per follow-up and two
    per regression, never below 0."""
    return max(0, 4 - max(rounds - 1, 0) - followups - 2 * regressions)


def plural(n: int, what: str) -> str:
    """`n` and `what`, with an s unless n is 1: "1 round", "3 rounds"."""
    return f"{n} {what}" + ("" if n == 1 else "s")


def reason(rounds: int, followups: int, regressions: int) -> str:
    """Why a merged PR scored what it did, written from its counts: "3 rounds, 1 follow-up"."""
    parts = [plural(rounds, "round")]
    parts += [plural(followups, "follow-up")] if followups else []
    parts += [plural(regressions, "regression")] if regressions else []
    return ", ".join(parts)


def chain_of(tid: str, tickets: dict[str, dict[str, Any]]) -> list[str]:
    """The tickets built on `tid`, in board order: those that need it or follow it up, and theirs."""
    found: set[str] = set()
    todo = [tid]
    while todo:
        x = todo.pop()
        for t in tickets.values():
            if (
                t["id"] not in found
                and t["id"] != tid
                and (x in t["needs"] or t["followup_of"] == x)
            ):
                found.add(t["id"])
                todo.append(t["id"])
    return [k for k in tickets if k in found]


def ready(t: dict[str, Any], tickets: dict[str, dict[str, Any]]) -> bool:
    return t["state"] == "open" and all(
        tickets.get(n, {}).get("state") == "done" for n in t["needs"]
    )


def stacked_on(t: dict[str, Any], tickets: dict[str, dict[str, Any]]) -> list[str]:
    """The tickets in review that `t` may be built on top of: every need is done, or in review with
    a PR. Empty when it cannot start that way."""
    needs = [tickets.get(n) for n in t["needs"]]
    if t["state"] != "open" or t["class"] == "qa" or not all(needs):
        return []
    below = [n for n in needs if n["state"] != "done"]
    return [n["id"] for n in below] if all(n["state"] == "review" and n["pr"] for n in below) else []


def waiting_on(t: dict[str, Any], tickets: dict[str, dict[str, Any]]) -> list[str]:
    out = []
    for n in t["needs"]:
        other = tickets.get(n)
        if other is None:
            out.append(f"{n} (not on the board)")
        elif other["state"] != "done":
            out.append(f"{n} ({other['state']})")
    return out


def roster(run: Path) -> dict[str, dict[str, Any]]:
    """The run's agents (agents.json, or its seats in Postgres) by tab, or {} when it has none."""
    data = store.store_for(run).roster_data()
    if data is None:
        return {}
    raws = data.get("agents") if isinstance(data, dict) else data
    pairs = raws.items() if isinstance(raws, dict) else ((None, r) for r in raws or [])
    out = {}
    for key, r in pairs:
        if isinstance(r, dict) and (r.get("tab_title") or key):
            out[str(r.get("tab_title") or key)] = r
    return out


# ------------------------------------------------------------------------------------------ live


def team_settings(run: Path) -> dict[str, Any]:
    """The run's team.toml, or {} when it is missing or unreadable."""
    import tomllib

    try:
        return tomllib.loads((run / "team.toml").read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def step_class(run: Path, cls: str | None) -> str | None:
    """`cls` checked against team.toml's step classes (any name when the run has none)."""
    if cls is None:
        return None
    cls = one_line(cls, "class", 40)
    steps = team_settings(run).get("steps") or {}
    if steps and cls not in steps:
        raise BoardError(f"{cls!r} is not a step class in team.toml ({', '.join(steps)})")
    return cls


def class_rung(run: Path, cls: str | None) -> str | None:
    """The rung team.toml gives step class `cls`; None when it names none."""
    step = (team_settings(run).get("steps") or {}).get(cls or "") or {}
    rung = step.get("rung")
    return rung if rung in RUNGS else None


def seat_rung(run: Path, seat: str) -> str | None:
    """The rung the run's lineup puts `seat` on: its `rungs` key names seats by model_window. A
    model listed on XHIGH and on a lower rung sits on XHIGH only when its seat launches at high,
    xhigh or max effort (`reasoning`), else on the highest lower rung that lists it. None when the
    lineup has no rungs or does not place this seat."""
    try:
        rungs = json.loads((run / "lineup.json").read_text()).get("rungs")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(rungs, dict):
        return None
    s = lineup_seat(run, seat)
    window = s.get("model_window") or seat
    listed = [r for r in reversed(RUNGS) if window in (rungs.get(r) or [])]
    if len(listed) > 1 and str(s.get("reasoning") or "") not in TOP_EFFORTS:
        listed = [r for r in listed if r != RUNGS[-1]]
    return listed[0] if listed else None


def above(run: Path, seat: str, t: dict[str, Any]) -> str | None:
    """Why `seat` may not take `t`: its class's rung is above the seat's. None when it may, or
    when the ticket's class, the class's rung or the seat's rung is not known."""
    need, has = class_rung(run, t["class"]), seat_rung(run, seat)
    if need and has and RUNGS.index(has) < RUNGS.index(need):
        return f"{t['id']} is {t['class']} work, rung {need}; {seat} is on {has}"
    return None


def stopped(t: dict[str, Any]) -> str:
    return (
        f"{t['id']} has {t['findings'].count(t['stop'])} findings of {t['stop']!r}: no more patches until "
        f"the orchestrator records `board.py ruling {t['id']} redesign \"<what changes>\"`"
    )


def roster_file(run: Path) -> dict[str, Any]:
    data = store.store_for(run).roster_data()
    return data if isinstance(data, dict) else {}


def ask(argv: list[str], timeout: int = 10) -> str | None:
    """A read-only command's output, or None when it cannot be run or fails."""
    try:
        r = subprocess.run(
            argv,
            capture_output=True,
            check=False,
            text=True,
            timeout=timeout,
            # a git status killed at the timeout would leave index.lock behind, and the next commit is refused
            env={**os.environ, "CMUX_QUIET": "1", "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def rex_session(
    data: dict[str, Any],
    agents: dict[str, dict[str, Any]],
    server: str | None,
    others: set[str] | None = None,
) -> dict[str, Any] | None:
    """The live Rex session a roster names: by its `session` (an id, which Rex never reuses, or a
    label), else by its `workspace` label (orchestra.py's: the session was made again), else, for
    a roster that names no session, the one session holding its seats' blocks. `others` are the
    session ids other runs recorded: never this run's by label. None unless exactly one answers."""
    listed = rexcli.sessions(server)
    sid, label = str(data.get("session") or ""), str(data.get("workspace") or "")
    found = [s for s in listed if sid and sid in (s.get("session_id"), s.get("label"))]
    if not found and others:
        listed = [s for s in listed if s.get("session_id") not in others]
    if not found and label:
        found = [s for s in listed if s.get("label") == label]
    if not found and not sid:
        blocks = {str(a.get("block")) for a in agents.values() if a.get("block")}
        holders = {
            held for b, (held, _) in (rexcli.live_blocks(server) if blocks else {}).items()
            if b in blocks
        }  # fmt: skip
        found = [s for s in listed if s.get("label") in holders]
    return found[0] if len(found) == 1 else None


def live_tabs(run: Path) -> dict[str, str] | None:
    """The run's seats as they are right now, {tab: block or tmux target}, in tab order. None
    when that cannot be told: no roster, the check is off, Rex or tmux does not answer, or the
    run's session is gone."""
    return live_reading(run)[0]


def live_reading(run: Path) -> tuple[dict[str, str] | None, bool]:
    """live_tabs, and whether the run is over: its own session is closed and the open one that
    carries its label is another run's (in tmux, the sessions of its seats are), so there is
    nothing left for its watcher to keep."""
    data = roster_file(run)
    if not data or os.environ.get("BOARD_LIVE") == "0":
        return None, False
    if data.get("transport") == "tmux":
        sock = str(data.get("tmux_socket") or "")
        # a path (cmux local-tmux's server.sock) is -S and must exist; a bare name is -L
        if not sock or ("/" in sock and not Path(sock).exists()):
            return None, False
        exe = shlex.split(
            os.environ.get("LANES_TMUX")
            or shutil.which("tmux")
            or "/opt/homebrew/bin/tmux"  # the same lookup as lanes_up.py
        )
        flag = "-S" if "/" in sock else "-L"
        # a seat's tmux_target is a session name (issue lanes) or a pane id (the server's %N); a
        # seat is live when its target or its own session is. Its session is the one the roster
        # records (`tmux_session`, prefixed when two teams share the server), else its tab name.
        fmt = "#{session_name}\t#{pane_id}\t#{session_created}\t#{@team-run}"
        out = ask([*exe, flag, sock, "list-panes", "-a", "-F", fmt])
        if out is None:
            return None, False
        at: dict[str, tuple[str, str]] = {}  # session or pane -> when it was made, and for which run
        for line in out.splitlines():
            name, pane, born, owner = (line.split("\t") + [""] * 4)[:4]
            at[name] = at[pane] = born, owner
        tabs, taken = {}, False
        for tab, a in roster(run).items():
            found = at.get(str(a.get("tmux_session") or tab)) or at.get(str(a.get("tmux_target") or ""))
            if found is None:
                continue
            born, owner = found
            made = a.get("tmux_session_created")
            if (owner and Path(owner).resolve() != run.resolve()) or (made and born and made != born):
                taken = True
            else:
                tabs[tab] = str(a.get("tmux_target") or tab)
        return tabs, taken and not tabs
    if data.get("transport") != "rex":
        return None, False
    # the roster's host, as team.py reads it; the rex CLI's own 10 s timeout bounds each call
    server = str(data.get("rex_server") or "") or None
    others = store.store_for(run).other_sessions()
    try:
        session = rex_session(data, roster(run), server, others)
        if session is None:
            label = str(data.get("workspace") or "")
            taken = [s for s in rexcli.sessions(server) if s.get("session_id") in others]
            return None, bool(label) and any(s.get("label") == label for s in taken)
        tabs = rexcli.tabs(str(session["session_id"]), server)
    except rexcli.RexError:
        return None, False
    # the board's own tab and Slack's are terminals too, but never seats
    board = str(data.get("board_block") or "")
    return {
        label: t["block_id"]
        for label, t in tabs.items()
        if label not in (BOARD_TAB, SLACK_TAB) and t["block_id"] != board
    }, False


def lineup_seat(run: Path, tab: str) -> dict[str, Any]:
    """What the run's lineup says a tab of this name runs: the seat of that name, else the seat
    whose model_window is that name (a tab added by hand is usually named after its model).
    The lineup's `agents` may be an object or a list, as orchestra.py accepts."""
    try:
        data = json.loads((run / "lineup.json").read_text())
    except (OSError, ValueError):
        return {}
    raws = data.get("agents") if isinstance(data, dict) else data
    pairs = raws.items() if isinstance(raws, dict) else ((None, r) for r in raws or [])
    named = {
        str(r.get("tab_title") or key or ""): r
        for key, r in pairs
        if isinstance(r, dict)
    }
    hit = named.get(tab) or next(
        (r for r in named.values() if r.get("model_window") == tab), None
    )
    keys = ("cli", "model", "reasoning", "model_window", "command")
    return {k: hit[k] for k in keys if k in hit} if hit else {}


def renamed_tabs(listed: Any, live: dict[str, str] | None) -> dict[str, str]:
    """{seat: the open tab it is in now} for seats of a roster's `agents` (`listed`) whose tab no longer
    carries their name: the
    roster entry's block is open under a label no seat has (the tab was renamed by hand; Rex keeps
    a block's id through a rename), or the entry was edited to a new tab_title and its key is the
    old seat name."""
    if not live or not isinstance(listed, dict):
        return {}
    entries = {k: a for k, a in listed.items() if isinstance(a, dict)}
    titles = {str(a.get("tab_title") or k) for k, a in entries.items()}
    by_block = {ref: title for title, ref in live.items() if ref}
    out = {}
    for key, a in entries.items():
        title = str(a.get("tab_title") or key)
        if title in live:
            if key != title:
                out[key] = title
            continue
        now = by_block.get(str(a.get("block") or ""))
        if now and now not in titles:
            out[title] = now
    return out


def sync_roster(run: Path, tabs: dict[str, str]) -> list[str]:
    """Make an orchestra.py run's agents.json match the open tabs. Returns what changed, one line
    each. A seat whose tab was renamed keeps its entry and its name: the block is still its own.
    Issue lanes (a roster with `lanes_workspace`) are left as lanes_up.py wrote them, so a closed
    lane stays on the board as gone, as it did under tmux."""
    data = roster_file(run)
    agents = data.get("agents")
    if (
        data.get("transport") != "rex"
        or data.get("lanes_workspace")
        or not isinstance(agents, dict)
    ):
        return []
    if not tabs:
        return []  # an empty session is more likely a bad read than a team that left
    renamed = renamed_tabs(agents, tabs)
    title_of = {
        key: str(a.get("tab_title") or key)
        for key, a in agents.items()
        if isinstance(a, dict)
    }
    changed = []
    for key, title in title_of.items():
        if title in tabs:
            if tabs[title] and agents[key].get("block") != tabs[title]:
                agents[key]["block"] = tabs[title]
                changed.append(f"{title}: now {tabs[title]}")
        elif title not in renamed:
            del agents[key]
            changed.append(f"{title}: tab closed, left the roster")
    for title, block in tabs.items():
        if title in title_of.values() or title in renamed.values():
            continue
        role = "orchestrator" if title == "orchestrator" else "agent"
        agents[title] = {
            "tab_title": title,
            "role": role,
            "block": block,
            **lineup_seat(run, title),
        }
        changed.append(
            f"{title}: new tab, joined the roster as {agents[title].get('model') or 'an unknown model'}"
        )
    if changed:
        st = store.store_for(run)
        if st.pg:  # the seats table keeps every seat's history; there is no file to keep
            st.write_roster(data)
            return changed
        dst = run / "agents.json"
        keep = run / f"agents.{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
        if not keep.exists():
            keep.write_text(dst.read_text())
        write_atomic(dst, json.dumps(data, indent=2) + "\n")
    return changed


# --------------------------------------------------------------------------------------- changes


# What of a handoff or an answer stays whole on its row, which outlives the lane's run folder and its
# notes: a finding past 300 was refused 37 times in 24 sessions (2026-12-13).
FINDING_LIMIT = 600


def one_line(text: str | None, what: str, limit: int = 300) -> str:
    text = (text or "").strip()
    if not text or "\n" in text:
        raise BoardError(f"{what} must be one non-empty line")
    if CONTROL.search(text):
        raise BoardError(f"{what} holds a control character")
    if len(text) > limit:
        raise BoardError(
            f"{what} is over {limit} characters: shorten it to what was found and what is left;"
            " a file in the run folder is deleted with the lane, so never name one in place of the finding"
        )
    return text


LONG = 300  # past this a note's full text goes to a file
HEAD = 240  # what the row keeps of such a note


def kept(run: Path, text: str | None, what: str, tid: str, long: int = LONG) -> str:
    """`one_line`, except that a line over `long` characters is written whole to RUN/notes/ID-<UTC>.md
    and the row keeps its first HEAD characters (more by as much as `long` is over LONG) and that file's path."""
    text = secrets_hidden.hide(one_line(text, what, sys.maxsize))  # the file as the row: `event` hides them there
    if len(text) <= long:
        return text
    if not TICKET_ID.match(tid):  # it names the file: before the ticket is looked up, it is only what was typed
        raise BoardError(f"no such ticket: {tid}")
    notes = run / "notes"
    try:
        notes.mkdir(parents=True, exist_ok=True)
        path = notes / f"{tid}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.md"
        path.write_text(text + "\n")
    except OSError as e:
        raise BoardError(f"cannot keep the {what}'s full text: {e.strerror}")
    return f"{text[: HEAD + long - LONG]} … full text: {path}"


def seat_of(args: argparse.Namespace, run: Path) -> str:
    seat = (args.seat or os.environ.get("TEAM_SEAT") or "").strip()
    if not seat:
        raise BoardError("say who you are: --seat SEAT, or set TEAM_SEAT")
    if not SEAT_NAME.match(seat):
        raise BoardError(f"seat {seat!r} is not a seat name")
    seats = roster(run)
    if seats and seat not in seats and seat not in chiefs():
        raise BoardError(
            f"seat {seat!r} is not in the run's roster; seats: {', '.join(seats)}"
        )
    return seat


def ticket(tickets: dict[str, dict[str, Any]], tid: str) -> dict[str, Any]:
    if tid not in tickets:
        raise BoardError(f"no ticket {tid!r} on the board")
    return tickets[tid]


def holder_or_chief(seat: str, t: dict[str, Any], verb: str) -> None:
    if seat in chiefs() or seat == t["seat"]:
        return
    who = t["seat"] or "nobody"
    raise Refused(
        f"{t['id']} is held by {who}; only its holder or the orchestrator can {verb}"
    )


def owner_or_chief(seat: str, t: dict[str, Any], verb: str) -> None:
    if seat in chiefs() or seat == (t["seat"] or t["owner"]):
        return
    raise Refused(
        f"{t['id']} was last held by {t['owner'] or 'nobody'}; only that seat or the orchestrator"
        f" can {verb}"
    )


def change(
    run: Path, build: Callable[[dict[str, dict[str, Any]]], list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    """Under the lock: fold the log, let `build` validate and return new events, build the views
    from the result, and only then append the events and write the views. A view that fails to
    build stops the change before anything is written. A store with no views of its own (Postgres)
    builds none: the board server draws the page from the store."""
    if not run.is_dir():
        raise BoardError(f"run folder {run} is missing; start the run first")
    st = store.store_for(run)
    with locked(run):
        if ended_marker(run).exists():
            raise Refused("the team has ended (`board left --end` ran): the board takes no more changes")
        events, _ = read_events(run)
        new = build(fold(events))
        drawn = views(run, events + new) if st.writes_views else None
        st.append_events(new)
        save_grades(run, st, events + new, new)
        if drawn:
            try:
                write_views(run, *drawn)
            except OSError as e:  # the events are recorded; only the views are stale
                print(
                    f"warning: recorded, but the board views were not written ({e}); "
                    "run `board.py render`, do not repeat the command",
                    file=sys.stderr,
                )
    wake.nudge_events(run, new)  # after the lock: what wakes reads the events and holds it for itself
    return new


def save_grades(run: Path, st: Any, events: list[dict[str, Any]], new: list[dict[str, Any]]) -> None:
    """Bring the saved grades of the finished or blocked tickets `new` touched up to date with `events`. The events are the
    record: a grade that cannot be saved now is saved at the ticket's next change, so it never fails the command."""
    touched = {str(e["id"]) for e in new if e["op"] not in UNSHOWN}
    events = [{"run_id": st.run_id} | e for e in events]  # as the store gives them back
    if any(e["op"] in ("mistake", "wrong") for e in new):  # about a seat: they count on the tickets it had
        touched |= {tid for e in new if e.get("for_seat") for tid, _ in mistaken(events, str(e["for_seat"]), struck=True)}
    if not touched - {NO_TICKET}:
        return
    # A follow-up costs its ticket a point, and gives it back when it is moved to another.
    touched |= {str(e["followup_of"]) for e in events if e.get("followup_of") and str(e["id"]) in touched}
    tickets = fold(events)
    try:
        for tid in sorted(touched & tickets.keys()):
            t, saved = tickets[tid], st.grades(tid)
            entries = every_grade(events, tickets, tid, roster(run))
            if entries != saved and (saved or t["state"] in ("review", "done", *BLOCKED) or t["outcome"]):
                st.save_grades(tid, entries)
    except (pg.PgError, OSError, ValueError) as e:
        print(f"warning: recorded, but the grades table was not updated ({e}); do not repeat the command", file=sys.stderr)


def event(seat: str, op: str, tid: str, **fields: Any) -> dict[str, Any]:
    """One event; fields that are None, empty, or False are left out (0 is kept: `0 == False`). The
    record is shown on the board and kept, so a secret in it is hidden."""
    return {"ts": now(), "by": seat, "op": op, "id": tid} | {
        k: secrets_hidden.hide(v)
        for k, v in fields.items()
        if not (v is None or v is False or (isinstance(v, (str, list)) and not v))
    }


def where(args: argparse.Namespace) -> dict[str, Any]:
    """--branch, --worktree, --pr and --repo as event fields (a worktree as an absolute path)."""
    out: dict[str, Any] = {}
    if getattr(args, "branch", None):
        out["branch"] = one_line(args.branch, "branch", 200)
    if getattr(args, "worktree", None):
        out["worktree"] = str(Path(args.worktree).expanduser().resolve())
    if getattr(args, "pr", None) is not None:
        out["pr"] = args.pr
    if (repo := repo_of(args)) is not None:
        out["repo"] = repo
    return out


def split_ids(text: str | None) -> list[str]:
    ids = [x.strip() for x in (text or "").replace(" ", ",").split(",") if x.strip()]
    for x in ids:
        if not TICKET_ID.match(x):
            raise BoardError(f"{x!r} is not a ticket id")
    return ids


def cmd_add(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    title = one_line(sys.stdin.read() if args.title == "-" else args.title, "title", 200)
    needs = split_ids(args.needs)
    spec = spec_fields(args.spec)
    cls = step_class(run, args.cls)
    difficulty = one_line(args.difficulty, "difficulty", sys.maxsize) if args.difficulty else None

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        tid = args.id or next_id(tickets)
        if not TICKET_ID.match(tid):
            raise BoardError(f"{tid!r} is not a ticket id (letters, digits, . _ -)")
        if tid in tickets:
            raise BoardError(f"ticket {tid} is already on the board")
        missing = [n for n in needs if n not in tickets]
        if missing:
            raise BoardError(
                f"needs names tickets not on the board: {', '.join(missing)}"
            )
        parent = on_board(args.followup_of, tickets)
        w = where(args)
        if (wt := w.get("worktree")) and Path(wt).is_dir():
            with using_directory(wt):
                pass
        if w.get("pr") is not None and not w.get("repo"):
            if inferred := origin_repo(w.get("worktree")):
                w["repo"] = inferred
        return [
            event(
                seat,
                "add",
                tid,
                title=title,
                needs=needs,
                prio=args.prio,
                followup_of=parent,
                difficulty=difficulty,
                **spec,
                **{"class": cls},
                **w,
            )
        ]

    e = change(run, build)[0]
    print(f"added {e['id']}: {title}")
    return 0


def spec_fields(path: str | None) -> dict[str, Any]:
    """A spec as event fields: its absolute path and its text, kept so a run on another machine can
    write it back. `event` hides any secret in it. An unreadable file keeps only its path."""
    if not path:
        return {}
    spec = Path(path).expanduser().resolve()
    try:
        return {"spec": str(spec), "spec_text": spec.read_text()}
    except (OSError, UnicodeDecodeError):
        return {"spec": str(spec)}


def next_id(tickets: dict[str, dict[str, Any]]) -> str:
    nums = [int(t[1:]) for t in tickets if re.fullmatch(r"T\d+", t)]
    return f"T{max(nums, default=0) + 1}"


def cmd_import_epic(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    try:
        specs = epic.load(Path(args.folder).expanduser())
    except epic.EpicError as e:
        raise BoardError(str(e))

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for s in specs:
            if s.status in epic.STOPPED or s.pr in tickets:
                continue
            if not TICKET_ID.match(s.pr):
                raise BoardError(f"{s.path.name}: pr {s.pr!r} cannot be a ticket id")
            needs, outside = [], []
            for ref in s.needs:
                got = epic.resolve(ref, specs)
                if got is None:
                    raise BoardError(
                        f"{s.path.name}: needs {ref!r} names no spec (run epic.py check)"
                    )
                if ref.startswith("#"):
                    outside.append(ref)
                needs += [g for g in got if g != s.pr and g not in needs]
            title = re.sub(r"^PR\s+\S+?:\s*", "", s.title) or s.path.stem
            try:
                cls = step_class(run, s.cls)
            except BoardError as e:
                raise BoardError(f"{s.path.name}: {e}")
            out.append(
                event(
                    seat,
                    "add",
                    s.pr,
                    title=title[:200],
                    needs=needs,
                    waits_on=outside,
                    prio=int(s.tier) if s.tier.isdigit() else 99,
                    **spec_fields(str(s.path)),
                    branch=s.branch or None,
                    **{"class": cls},
                )
            )
        return out

    new = change(run, build)
    skipped = len(specs) - len(new)
    print(
        f"added {len(new)} tickets from {len(specs)} specs ({skipped} already on the board or held)"
    )
    limit = team_settings(run).get("max_pr_lines")
    added = {e["id"] for e in new}
    for s in (s for s in specs if s.pr in added):
        if s.cls is None:
            print(f"warning: {s.path.name} names no class, so take checks no rung for it")
        if isinstance(limit, int) and s.size is not None and s.size > limit:
            print(f"warning: {s.path.name} estimates {s.size} lines, over max_pr_lines {limit}: split it")
    stopped = {s.pr: s.status for s in specs if s.status in epic.STOPPED}
    for e in new:
        for n in e.get("needs") or []:
            if n in stopped:
                print(
                    f"warning: {e['id']} needs {n}, which is {stopped[n]} and not on the board"
                )
    return 0


def free_seat(seat: str, tickets: dict[str, dict[str, Any]]) -> None:
    """Refused when `seat` holds a ticket."""
    held = [t["id"] for t in tickets.values() if t["state"] == "taken" and t["seat"] == seat]
    if held:
        raise Refused(
            f"{seat} holds {held[0]}: put it back (put, drop or block) before taking another"
        )


def can_start(t: dict[str, Any], tickets: dict[str, dict[str, Any]]) -> None:
    """Refused unless open ticket `t`'s needs are done, or it stacks on ones in review."""
    if not ready(t, tickets) and not stacked_on(t, tickets):
        raise Refused(f"{t['id']} waits on {', '.join(waiting_on(t, tickets))}")


def may_take(
    run: Path, seat: str, tid: str, tickets: dict[str, dict[str, Any]], outside_merged: bool
) -> dict[str, Any]:
    """Ticket `tid` when `seat` may take it by name, else Refused: what `take ID` and `team.py
    assign` check."""
    free_seat(seat, tickets)
    t = ticket(tickets, tid)
    if t["state"] == "taken":
        raise Refused(f"{t['id']} is taken by {t['seat']}")
    if t["state"] != "open":
        raise Refused(f"{t['id']} is {t['state']}, not open")
    can_start(t, tickets)
    if t["waits_on"] and not outside_merged:
        prs = ", ".join(t["waits_on"])
        raise Refused(
            f"{t['id']} needs outside PR {prs}: check it merged (gh pr view), "
            f"then take {t['id']} --outside-merged"
        )
    if t["stop"]:
        raise Refused(stopped(t))
    why = above(run, seat, t)
    if why:
        raise Refused(f"{why}; ask the orchestrator to hand it to a seat on that rung")
    must_come_back(run, t)
    return t


def carried_loss(run: Path, t: dict[str, Any]) -> tuple[bool, bool]:
    """Whether ticket `t`, carried from an earlier run, has lost its spec file, and its worktree."""
    mine = store.store_for(run).run_id
    if not any(e["op"] == "add" and str(e["id"]) == t["id"] and not ours(e, mine) for e in read_events(run)[0]):
        return False, False
    spec, tree = (bool(t[k]) and not Path(t[k]).exists() for k in ("spec", "worktree"))
    return spec, tree


def must_come_back(run: Path, t: dict[str, Any]) -> None:
    """Refused when carried ticket `t` lost its spec with no text kept, or its worktree with no branch."""
    spec, tree = carried_loss(run, t)
    no_spec, no_tree = spec and not t["spec_text"], tree and not t["branch"]
    if not (no_spec or no_tree):
        return
    tid = t["id"]
    if no_spec and no_tree:
        raise Refused(
            f"{tid} was carried from an earlier run and its spec and worktree (with no branch) are gone:"
            f" ask the orchestrator to close it, re-spec it (`board note {tid} --spec PATH`),"
            f' and record its branch (`board note {tid} "its branch" --branch BRANCH`) or clear the missing worktree (`board note {tid} --worktree ""`)'
        )
    if no_spec:
        raise Refused(
            f"{tid} was carried from an earlier run and its spec is gone:"
            f" ask the orchestrator to close it or re-spec it (`board note {tid} --spec PATH`)"
        )
    raise Refused(
        f"{tid} was carried from an earlier run and its worktree is gone (with no branch):"
        f' ask the orchestrator to close it, record its branch (`board note {tid} "its branch" --branch BRANCH`),'
        f' or clear the missing worktree (`board note {tid} --worktree ""`)'
    )


PR_NOW = (  # one line: gh passes it as a field
    "query($owner: String!, $name: String!, $number: Int!) {"
    " repository(owner: $owner, name: $name) { pullRequest(number: $number) { state mergeable mergeStateStatus"
    " commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } } }"
)
THREADS = (
    "query($owner: String!, $name: String!, $number: Int!, $after: String) {"
    " repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
    " author { login }"
    " reviewThreads(first: 100, after: $after) { nodes { id isResolved"
    " firstComment: comments(first: 1) { nodes { author { login } } }"
    " lastComment: comments(last: 1) { totalCount nodes { author { login } } } }"
    " pageInfo { hasNextPage endCursor } } } } }"
)


def holds_now(run: Path, events: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """seat -> rule -> the hold it is under in this run. One about a ticket also ends when the ticket
    is done or another seat's, or is what the rule asked for: run, or with no PR left to finish."""
    mine, tickets = store.store_for(run).run_id, fold(events)

    def over(e: dict[str, Any]) -> bool:
        t = tickets.get(str(e.get("about")))
        if t is None:
            return False
        fixed = {"no-run": t["ran"], "own-pr": not unmerged(t)}.get(str(e.get("rule")))
        return bool(fixed) or t["state"] == "done" or (t["seat"] or t["owner"]) != e.get("for_seat")

    return holds.open_holds(
        e for e in events if e["op"] in ("hold", "release") and ours(e, mine) and not over(e)
    )


def rule(
    run: Path,
    seat: str,
    name: str,
    broke: str | None,
    about: str | None = None,
    events: list[dict[str, Any]] | None = None,
) -> None:
    """Hold `seat` under rule `name` and refuse, when `broke` says what to fix (on ticket `about`);
    else end that hold. The person is never held. `events` are the run's, when already read."""
    if seat == human.seat():
        return
    if events is None:
        events, _ = read_events(run)
    if bool(broke) != (name in holds_now(run, events).get(seat, {})):
        text = broke or f"fixed: {holds.RULES[name]}"
        e = event(seat, "hold" if broke else "release", NO_TICKET, rule=name, for_seat=seat, text=text, about=about)
        change(run, lambda _: [e])
        if broke and name != "skills":  # the seat clears that one itself, by reading the file
            tell_orchestrator(run, seat, f"{seat} is held: {broke}")
    if broke:
        raise Refused(broke)


def tell_orchestrator(run: Path, seat: str, text: str) -> None:
    """Message the orchestrator about `seat`, from a seat of a live run, without waiting for it to
    arrive. The orchestrator is not told of a refusal it just got itself."""
    if os.environ.get("TEAM_SEAT") in (None, "orchestrator") or "orchestrator" not in roster(run):
        return
    script = Path(__file__).resolve().parent / "team.py"
    try:
        subprocess.Popen(
            [sys.executable, str(script), "--run", str(run), "send", "orchestrator", text, "--from", seat],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as e:  # the hold is on the board; the refusal it came with still stands
        print(f"warning: the orchestrator was not told ({e})", file=sys.stderr)


def wanted_skills(tickets: dict[str, dict[str, Any]], seat: str) -> list[str]:
    """The skills `seat` reads before it ships anything: the orchestrator's own, or those of the
    ticket it holds or has in review. None for a seat with no ticket."""
    if seat == "orchestrator":
        return roles.orchestrator()
    taken = [t for t in tickets.values() if t["state"] == "taken" and t["seat"] == seat]
    t = taken[0] if taken else in_review(tickets).get(seat)
    return roles.skills(t["class"]) if t else []


def _thread_answered(node: dict[str, Any], pr_author: str | None) -> bool:
    """Whether an unresolved thread already has a PR-author reply after a reviewer's first comment."""
    if not pr_author:
        return False
    first_nodes = (node.get("firstComment") or {}).get("nodes") or []
    last = node.get("lastComment") or {}
    last_nodes = last.get("nodes") or []
    total = last.get("totalCount")
    if not isinstance(total, int) or total < 2 or not first_nodes or not last_nodes:
        return False
    first_login = ((first_nodes[0] or {}).get("author") or {}).get("login")
    last_login = ((last_nodes[-1] or {}).get("author") or {}).get("login")
    return bool(first_login and last_login) and first_login != pr_author and last_login == pr_author


def open_threads(
    number: int, cwd: str | None, repo: str | None = None, unanswered: bool = False
) -> list[str]:
    """The id of each unresolved review thread on PR `number`, read to the last page.
    With `unanswered=True`, skips threads where a reviewer opened and the PR author posted the latest reply."""
    out: list[str] = []
    after: dict[str, str] = {}
    while True:
        got = gh_graphql({"number": number, **after}, cwd, repo, THREADS)
        pr = ((got.get("data") or {}).get("repository") or {}).get("pullRequest")
        if not pr:
            raise BoardError(f"GitHub has no PR {number} in that repo")
        pr_author = (pr.get("author") or {}).get("login")
        page = pr["reviewThreads"]
        out += [
            n["id"]
            for n in page["nodes"]
            if not n["isResolved"] and not (unanswered and _thread_answered(n, pr_author))
        ]
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = {"after": page["pageInfo"]["endCursor"]}


def pr_needs(t: dict[str, Any], cwd: str | None, unanswered: bool = False) -> str | None:
    """What ticket `t`'s open PR still needs from its seat, read from GitHub (`cwd` is in its repo),
    which works out whether a PR conflicts only once asked: an unknown is asked again."""
    repo = t.get("repo")
    for wait in (2, 2, 0):
        got = gh_graphql({"number": int(t["pr"])}, cwd, repo, PR_NOW)
        p = ((got.get("data") or {}).get("repository") or {}).get("pullRequest")
        if not p or p["state"] != "OPEN":
            return None
        if p["mergeable"] != "UNKNOWN":
            break
        time.sleep(wait)
    threads = len(open_threads(int(t["pr"]), cwd, repo, unanswered=unanswered))
    tips = p["commits"]["nodes"]
    needs = [f"{plural(threads, 'open review thread')}"] if threads else []
    needs += ["a conflict with its base"] if p["mergeable"] == "CONFLICTING" else []
    needs += ["failing checks"] if tips and blocking(p, tips[0]["commit"]) in ("FAILURE", "ERROR") else []
    return ", ".join(needs) or None


def unmerged(t: dict[str, Any]) -> bool:
    """Whether ticket `t` has a PR someone should be on: not merged, done, blocked or waiting."""
    return bool(t["pr"]) and t["state"] in ("open", "taken", "review") and not merged_pr(t)


def left_prs(
    run: Path, tickets: dict[str, dict[str, Any]], live: dict[str, str] | None
) -> list[dict[str, Any]]:
    """The tickets with an unmerged PR and no seat of this run on it: none in an open tab of `live`
    (live_tabs) when the tabs can be read, as issue lanes keep a closed lane in the roster, else
    none in the roster."""
    agents = roster(run)
    on = set(agents) if live is None else set(live) | set(renamed_tabs(roster_file(run).get("agents"), live))
    return [
        t
        for t in tickets.values()
        if unmerged(t)
        and (t["state"] == "open" or (agents and (t["seat"] or t["owner"]) not in on))
    ]


def pr_checked(run: Path, t: dict[str, Any], unanswered: bool = False) -> str | None:
    """pr_needs, or None with a warning when GitHub cannot be read. The repo is the ticket's
    recorded `repo`, else its worktree's, else the one the run's seats were started in, never that
    of whatever folder the caller is in."""
    repo = t.get("repo")
    home = str(roster_file(run).get("dir") or "")
    cwd = workdir(t) or (home if not repo and home and Path(home).is_dir() else None)
    try:
        if cwd is None and not (repo or os.environ.get("GH_REPO")):
            raise BoardError("its worktree is not on this machine; set GH_REPO")
        return pr_needs(t, cwd, unanswered=True) if unanswered else pr_needs(t, cwd)
    except BoardError as e:
        print(f"warning: PR {t['pr']} ({t['id']}) was not checked ({e})", file=sys.stderr)
        return None


def before_take(run: Path, seat: str, t: dict[str, Any] | None, hold: bool = True) -> None:
    """Refused when a PR comes before `seat` starting `t` (None: nothing is free to take): one of its
    own that needs work, or, unless `t` has a PR to carry on with, one that needs work and has no
    seat. A PR that cannot move is blocked (`board block`), which clears the way. Its own PR holds
    the seat, and the hold ends once that is fixed; with `hold` False (minder.py's count, `team assign`,
    `board reassign`) it only refuses, so it never holds or releases a seat."""
    tickets = tickets_now(run)
    for x in tickets.values():
        if unmerged(x) and x["state"] == "review" and x["owner"] == seat and (needs := pr_checked(run, x)):
            broke = f"PR {x['pr']} ({x['id']}) is {seat}'s and has {needs}: finish it before another ticket"
            if not hold:
                raise Refused(broke)
            rule(run, seat, "own-pr", broke, x["id"])
    if hold:
        rule(run, seat, "own-pr", None)
    if t and t["pr"]:
        return
    left = [f"PR {x['pr']} ({x['id']}) has {needs}" for x in left_prs(run, with_assigned(tickets), live_tabs(run)) if (needs := pr_checked(run, x))]
    if left:
        raise Refused(
            f"nobody is on these, and they come before new work: {'; '.join(left)}. The orchestrator "
            "gives each to a seat (`board reassign`), or blocks it (`board block`)"
        )


def first_free(run: Path, seat: str, tickets: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The ticket `seat` takes when it names none, or None. A ticket that also needs an outside PR
    is taken only by name, once that PR merged; one above the seat's rung, or held by the
    defect-class stop, is left for others."""
    free = [
        t
        for t in tickets.values()
        if ready(t, tickets) and not t["waits_on"] and not t["stop"] and not above(run, seat, t)
    ]
    return min(free, key=lambda t: (t["prio"], t["order"]), default=None)


def cmd_take(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    me = roster(run).get(seat, {})
    now_ = with_assigned(tickets_now(run), but=seat)
    # the ticket take would start, so a PR it carries on with passes the gate in both forms
    want = now_.get(args.id) if args.id else first_free(run, seat, now_)
    if want and want["state"] == "taken" and want["seat"] == seat:  # it has it already: what take prints
        return print_taken(run, seat, want["id"])
    if args.id and want and want["state"] == "review" and want["owner"] == seat and not merged_pr(want):
        if want["stop"]:
            raise Refused(stopped(want))
        return print_taken(run, seat, want["id"])  # its own PR is no other ticket: it carries on with it
    before_take(run, seat, want)
    tree: list[str] = []  # the gone worktree a carried ticket's branch makes again

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        tickets = with_assigned(tickets, but=seat)
        free_seat(seat, tickets)
        if args.id:
            t = may_take(run, seat, args.id, tickets, args.outside_merged)
        else:
            t = first_free(run, seat, tickets)
            if t is None:
                counts = {
                    s: sum(t["state"] == s for t in tickets.values()) for s in STATES
                }
                raise Refused(
                    "nothing is ready to take ("
                    + ", ".join(f"{n} {s}" for s, n in counts.items() if n)
                    + "); tell the orchestrator you are free"
                )
            if want and want["pr"] and t["id"] != want["id"]:  # the gate let it by for that PR only
                raise Refused("the board changed while you took a ticket: run `board take` again")
        if not args.id:  # may_take checked a named one
            must_come_back(run, t)
        spec_gone, tree_gone = carried_loss(run, t)
        back = {"spec": restore_spec(run, t)} if spec_gone else {}
        if tree_gone:
            tree[:] = [t["worktree"], t["branch"]]
        return [event(seat, "take", t["id"], model=me.get("model"), effort=me.get("reasoning"), worktree_gone=tree_gone, **back)]

    tid = change(run, build)[0]["id"]
    if tree:
        # the branch's name, not origin/<branch>: git checks out a local branch tracking it, not a detached head
        print(f"run first: git worktree add {shlex.quote(tree[0])} {shlex.quote(tree[1])}, from the repo's clone;"
              f" then board note {tid} \"worktree back\" --worktree {shlex.quote(tree[0])}")
    return print_taken(run, seat, tid)


def restore_spec(run: Path, t: dict[str, Any]) -> str:
    """Write carried ticket `t`'s kept spec text to RUN/plans/issues/ID.md, and return that path."""
    path = run / "plans" / "issues" / f"{t['id']}.md"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(t["spec_text"])
    except OSError as e:
        raise BoardError(f"cannot write {t['id']}'s spec back: {e.strerror}")
    return str(path.resolve())


def pre_push_hook(worktree: str | None) -> Path | None:
    """The worktree's pre-push hook (core.hooksPath followed), or None when it has no runnable one."""
    where = git(worktree, "rev-parse", "--git-path", "hooks/pre-push") if worktree else None
    hook = Path(worktree, where) if where else None
    return hook if hook and hook.is_file() and os.access(hook, os.X_OK) else None


def print_taken(run: Path, seat: str, tid: str) -> int:
    """What `seat` needs to start ticket `tid`, which it holds."""
    events, _ = read_events(run)
    tickets = fold(events)
    t = tickets[tid]
    print(f"{seat} took {t['id']}: {t['title']}")
    for key in ("spec", "branch", "worktree", "pr", "repo"):
        if t.get(key):
            print(f"  {key}: {t[key]}")
    if t["waits_on"]:
        print(f"  outside PR {', '.join(t['waits_on'])}: confirmed merged by {seat}")
    below = [x for x in (tickets.get(n) for n in t["needs"]) if x and x["state"] == "review"]
    for x in below:
        print(f"  stacked on {x['id']}, in review: PR {x['pr']}, branch {x['branch'] or '?'}")
    print(f"  rulings: {run / 'brief.md'}, \"This run's rulings\"")
    print(f"  skills, under {roles.SKILLS}: {', '.join(roles.skills(t['class']))}")
    check = team_settings(run).get("push_check")
    if isinstance(check, str) and check.strip():
        print(f"  before you push, run: {check.strip()} (team.toml push_check)")
    elif hook := pre_push_hook(t.get("worktree")):
        print(f"  the push itself runs {hook}: before it, run only the tests, linter and type checks of the"
              " files you changed, and the repo's docs or contract check when it takes under a minute"
              " (team.toml push_check is empty)")  # fmt: skip
    if t["handoff"]:
        print(f"  last handoff: {handoff_line(t)}")
    history = [
        x for x in events if x["id"] == t["id"] and x["op"] in ("note", "drop", "block")
    ]
    if history:
        print("  earlier on this ticket:")
        for x in history[-6:]:
            print(
                f"    {local(x['ts'])} {x['by']}: {x.get('text') or OP_TEXT[x['op']]}"
            )
    st = store.store_for(run)
    said = st.comments(t["id"]) if st.pg else []
    if said:
        print("  comments:")
        for c in said[-TAKE_COMMENTS:]:
            print(f"    {comment_text(c, '      ')}")
        if len(said) > TAKE_COMMENTS:
            print(f"    ({len(said) - TAKE_COMMENTS} earlier: board.py comments {t['id']})")
    return 0


# -------------------------------------------------------------------------------------- comments


def clean_comment(text: str | None) -> str:
    """A comment as it is kept: line ends made \\n, trimmed, 1 to COMMENT_MAX characters, and no
    control character but newline and tab."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise BoardError("a comment must not be empty")
    if len(text) > COMMENT_MAX:
        raise BoardError(f"a comment is at most {COMMENT_MAX} characters; this one is {len(text)}")
    if CONTROL.search(text):
        raise BoardError("a comment holds a control character (newlines and tabs are fine)")
    return text


def pg_store(run: Path) -> store.PgStore:
    st = store.store_for(run)
    if not st.pg:
        raise BoardError("comments need the Postgres record; this run keeps its record in files")
    return st


def add_comment(run: Path, seat: str, tid: str, text: str | None) -> dict[str, Any]:
    """Save `seat`'s comment on ticket `tid` and return the ticket. A comment changes no ticket's
    state, so it is not an event; it takes the board lock to refuse once the team has ended, and to
    return the ticket as it is when the comment is saved. It reads that ticket's events alone: the
    whole log took 4 s on a busy lane (2026-12-26)."""
    st = pg_store(run)
    body = clean_comment(text)
    with locked(run):
        if ended_marker(run).exists():
            raise BoardError("the team has ended (`board left --end` ran): the board takes no more comments")
        t = ticket(fold(read_events(run, tid)[0]), tid)
        st.append_comment(tid, seat, body)
    # a comment can be the run's first word (orchestrator_started): a listening minder or PR queue hears of it
    wake.nudge(run, "minder", b"b")
    wake.nudge(run, "pr_queue", b"p")
    wake.nudge(run, "slack", b"w")
    return t


def recipient(t: dict[str, Any], seats: Iterable[str]) -> str:
    """Who hears about a comment on `t`: its holder while taken, the seat that put it back while it
    is in review, else the orchestrator (also when that seat has left the roster)."""
    pick = {"taken": t.get("seat"), "review": t.get("owner")}.get(t["state"])
    return pick if pick and pick in set(seats) else "orchestrator"


def comment_text(c: dict[str, Any], indent: str) -> str:
    return f"{local(c['ts'])} {c['by']}: " + c["body"].replace("\n", "\n" + indent)


def cmd_comment(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    text = sys.stdin.read() if args.text == "-" else args.text
    t = add_comment(run, seat, args.id, text)
    print(f"{seat} commented on {t['id']}: {t['title']}")
    return 0


def cmd_comments(run: Path, args: argparse.Namespace) -> int:
    st = pg_store(run)
    ticket(fold(read_events(run)[0]), args.id)
    said = st.comments(args.id)
    if args.json:
        print(json.dumps(said, indent=2, ensure_ascii=False))
    elif not said:
        print(f"no comments on {args.id}")
    for c in [] if args.json else said:
        print(comment_text(c, "  "))
    return 0


# How a note calls a PR open, the surest form first: its URL, `PR B is open: 12`, `opened PR 12` or `open as PR 12`,
# then `PR 12 is open` or `#12 (docs) open`. A bare number counts only after `PR ... open:`, so no commit id does.
PR_REF = r"(?:\bPR #?|#|/pull/)(\d+)\b"
CALLED_OPEN = [re.compile(p) for p in (
    r"\b[Oo]pen(?:ed)?(?: as|:)? \S*/pull/(\d+)\b",
    r"\bPR\b[^:]{0,20} open: #?(\d+)(?=[,;.)]|$| at | head )",
    rf"(?:\b[Oo]pened|\bopen as|\bopen:) (?:[\w./-]+ )?{PR_REF}",
    rf"{PR_REF}(?: \([^)]*\))?,?(?: is)?(?: now)? \(?open\b(?! (?:threads?|findings?|questions?)\b)",
)]  # fmt: skip


def unlisted_pr(run: Path, tid: str, text: str) -> None:
    """Say so when `text` calls a PR open that ticket `tid` does not have: the PR queue tells nobody of a review
    on a PR no ticket has (four finished ones waited unseen in the run of 2026-12-24). A sentence that names the
    ticket's own PR too says how the two relate (`PR 12 open, base is #11`), so it is passed over: judged one PR at
    a time, 35,787 notes of 30 runs got four more reminders, all wrong."""
    own = tickets_now(run)[tid]["pr"]
    for sentence in re.split(r"(?<=[.;!?])\s+", secrets_hidden.hide(text)):
        n = next((int(m[1]) for p in CALLED_OPEN if (m := p.search(sentence))), own)
        if n != own and str(own) not in re.findall(PR_REF, sentence):
            print(f"PR {n} is not on {tid}, so nobody is told of its review. If it is this ticket's: `board note {tid}"
                  f' "PR open" --pr {n}`. A second PR needs a ticket of its own: ask the orchestrator.')
            return


def cmd_note(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    clear_tree = args.worktree == ""
    repo = repo_of(args)
    if args.text is None and not args.spec and not clear_tree and not repo:
        raise BoardError("say what: board note ID TEXT, or board note ID --spec PATH")
    if args.spec:  # the spec sets what the ticket is, so only a chief changes it
        chief(seat, "re-specs a ticket")
    if clear_tree:
        chief(seat, "clear a ticket's worktree")
    spec = spec_fields(args.spec)
    default_text = (
        f"re-specced: {spec.get('spec')}"
        if args.spec
        else "cleared missing worktree"
        if clear_tree
        else f"repo: {repo}"
    )
    text = kept(run, args.text if args.text is not None else default_text, "note", args.id)
    fields = where(args) | {"class": step_class(run, args.cls)} | spec
    if clear_tree:
        fields["worktree_gone"] = True
    held = ticket(tickets_now(run), args.id)
    # moves it to review, as `put` does, when its holder or a chief says so; anyone else only notes
    if args.pr is not None and held["state"] == "taken" and (seat == held["seat"] or seat in chiefs()):
        must_be_down(run, seat, held)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        if clear_tree and t["worktree"] and Path(t["worktree"]).exists():
            raise Refused(f"{t['id']}'s worktree still exists on disk; use board worktree-rm")
        if repo and t.get("repo") and t["repo"].lower() != repo.lower():
            chief(seat, "change a ticket's repo")
        if (wt := fields.get("worktree")) and Path(wt).is_dir():
            with using_directory(wt):
                pass
        rec_fields = dict(fields)
        if args.pr is not None and not rec_fields.get("repo") and not t.get("repo"):
            wt_dir = fields.get("worktree") if not clear_tree else None
            wt_dir = wt_dir if wt_dir and Path(wt_dir).is_dir() else (None if clear_tree else workdir(t))
            if inferred := origin_repo(wt_dir):
                rec_fields["repo"] = inferred
        note = event(seat, "note", args.id, text=text, **rec_fields)
        if args.cls:
            chief(seat, "set a ticket's class")
            holder = t["seat"]
            if (t["state"] == "taken" and t.get("handed_off") and not t.get("worked") and not implementation(note)
                    and class_rung(run, t["class"]) and not above(run, holder, t) and above(run, holder, note)):
                note["correction"] = secrets_hidden.hide({
                    "holder": holder, "taken_at": t["taken_at"], "from": t["class"], "to": fields["class"],
                })
        up = args.pr is not None and t["state"] == "taken" and (fields["class"] or t["class"]) != "qa"
        if up and (seat == t["seat"] or seat in chiefs()):  # its PR is up: in review
            return [event(seat, "put", args.id, pr=args.pr, repo=rec_fields.get("repo")), note]
        return [note]

    new = change(run, build)
    if new[0]["op"] == "put":
        warn_run(held | {k: v for k, v in fields.items() if v})
    print(f"{args.id}: {text}")
    wt = fields.get("worktree")
    if wt and Path(wt, ".githooks", "pre-push").is_file() and not pre_push_hook(wt):
        print(secrets_hidden.hide(
            f"{args.id}: git runs no pre-push hook in {wt}, so a push from it is unchecked: run `lane-ready` in it,"
            " or `chmod +x .githooks/pre-push && git config core.hooksPath .githooks`"
        ))  # fmt: skip
    if args.pr is None:  # checked too, 1,220 saved notes with --pr got three reminders, all wrong
        unlisted_pr(run, args.id, args.text or "")
    return 0


def run_problem(t: dict[str, Any] | None, head: str, *, remote: bool) -> str | None:
    ran = (t or {}).get("ran") or {}
    if ran.get("head") and ran["head"] != head:
        if remote:
            return f"real run on {ran['head'][:10]}, PR head {head[:10]}: run it again on the PR head"
        return f"real run on {ran['head'][:10]}, worktree HEAD {head[:10]}"
    if ran.get("head") and ran.get("dirty"):
        if remote:
            return "real run on uncommitted changes: commit and push them, or run it again on a clean worktree"
        return "real run on uncommitted changes"
    return None


def warn_run(t: dict[str, Any]) -> None:
    """Local advice only. Readiness still checks the remote head."""
    if t["class"] in NOT_RUN or not (t["ran"] or {}).get("head") or not (cwd := workdir(t)):
        return
    head = (ask(["git", "-C", cwd, "rev-parse", "HEAD"]) or "").strip()
    if head and (why := run_problem(t, head, remote=False)):
        print(secrets_hidden.hide(f"warning: {why}. Rerun `board ran {t['id']} <command>` on a clean commit."), file=sys.stderr)


def must_have_run(run: Path, seat: str, t: dict[str, Any], pr: Any) -> None:
    """Refused when ticket `t` has a PR and nobody recorded a real run of it. The seat whose ticket
    it is is held, whoever asked; the person is not refused."""
    if t["class"] in NOT_RUN or seat == human.seat():
        return
    none = pr and not t["ran"]
    how = f"run what it changed for real, with `board ran {t['id']} <command>`"
    broke = f"{t['id']} has no real run recorded: {how}" if none else None
    rule(run, t["seat"] or t["owner"] or seat, "no-run", broke, t["id"])


def must_be_down(run: Path, seat: str, t: dict[str, Any]) -> None:
    """Refused while something the seat whose ticket `t` is started still runs in its worktree or
    scratch. That seat is held, whoever asked; the person is not refused."""
    whose = t["seat"] or t["owner"]
    where_ = run_dir(t)
    if not whose or not where_ or seat == human.seat():
        return
    up = holds.left_running(where_, whose, run)
    broke = f"{whose} left this running in {where_}: {', '.join(up)}. Stop it first" if up else None
    rule(run, whose, "running", broke, t["id"])


@contextlib.contextmanager
def using_directory(path: str | Path, *, removing: bool = False) -> Iterator[int]:
    """Jobs share the directory lock. Cleanup needs it exclusively, even before the shell starts."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as e:
        raise Refused(f"cannot open {path}: {e.strerror}")
    try:
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if removing else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused(f"{path} still in use by a board job or cleanup; wait for it to finish")
        except OSError as e:
            raise Refused(f"cannot lock {path}: {e.strerror}")
        yield fd
    finally:
        os.close(fd)  # the detached shell inherits a copy; an explicit LOCK_UN would release its lock too


LANE_TRACE_ENV = ("SE_WORKFLOW_ID", "SE_WORKFLOW_LANE", "SE_WORKFLOW_RUN", "SE_WORKFLOW_SEAT")


def _clean_no_proxy(value: str) -> str:
    """Strip surrounding brackets from bare IPv6 host literals (such as `[::1]`) and deduplicate
    entries while preserving order and all other bypass entries."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in value.split(","):
        item = raw.strip()
        if not item:
            continue
        if item.startswith("[") and item.endswith("]"):
            inner = item[1:-1]
            try:
                ipaddress.IPv6Address(inner.split("%", 1)[0])
            except ValueError:
                pass
            else:
                item = inner
        if item not in seen:
            seen.add(item)
            out.append(item)
    return ",".join(out)


def child_env(run: Path, seat: str) -> dict[str, str]:
    """Environment for `board ran` / `board bg` children: keeps TEAM_RUN and TEAM_SEAT while
    stripping lane workflow-tracing variables so target-repo hooks and tests never inherit them,
    and normalizing bracketed IPv6 host literals in NO_PROXY/no_proxy."""
    env = {k: v for k, v in os.environ.items() if k not in LANE_TRACE_ENV} | {
        "TEAM_RUN": str(run),
        "TEAM_SEAT": seat,
    }
    for key in ("NO_PROXY", "no_proxy"):
        if key in env:
            env[key] = _clean_no_proxy(env[key])
    return env


def cmd_ran(run: Path, args: argparse.Namespace) -> int:
    """`ran ID COMMAND...`: run it in the ticket's worktree (a ticket with no PR: else its scratch) and
    record that it ran, and how it ended."""
    seat = seat_of(args, run)
    t = ticket(tickets_now(run), args.id)
    argv = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not argv:
        raise BoardError("say what to run: board ran ID COMMAND...")
    where_ = must_run_dir(t)  # a run in some other folder says nothing about this ticket
    git_ = where_ == workdir(t)  # a scratch is no commit: its run has an empty head
    if t["pr"] and not git_:  # board ready checks a PR's real run was on its head
        raise Refused(f"{t['id']} has PR {t['pr']}: run it in the PR's worktree, `board note {t['id']} \"<line>\" --worktree <path>`")
    line = argv[0] if len(argv) == 1 else shlex.join(argv)  # one quoted string is a shell line
    say_where(t["id"], where_)
    with using_directory(where_) as fd:
        if args.bg:
            return ran_in_background(run, seat, t["id"], argv, fd)
        head = ask(["git", "-C", where_, "rev-parse", "HEAD"]) if git_ else ""  # the commit it ran on: a commit made meanwhile is not run
        edits = ask(["git", "-C", where_, "status", "--porcelain"]) if git_ else ""  # None: git failed, or a slow disk took too long
        dirty = bool(edits)  # it ran edits no commit holds
        try:  # pipefail: `tests | tail` failed when the tests did
            code = subprocess.run(["bash", "-o", "pipefail", "-c", line], cwd=where_, check=False, pass_fds=(fd,), env=child_env(run, seat)).returncode
        except OSError as e:
            raise BoardError(f"cannot run bash: {e.strerror}")
    text = f"ran `{' '.join(line.split())}`: exit {code}"
    e = event(seat, "ran", t["id"], text=text, code=code, head=(head or "").strip(), dirty=dirty, scratch=not git_)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        now = ticket(tickets, args.id)
        if (now["reopens"], now["worktree"]) != (t["reopens"], t["worktree"]):
            raise Refused(f"{t['id']} was reopened or moved to another worktree while that ran; run it again")
        return [e]

    change(run, build)
    if e.get("scratch"):
        scope = "scratch (registered worktree missing, no commit)" if t["worktree"] else "scratch (no commit)"
    else:
        scope = f"worktree at {e['head']}" if e.get("head") else "worktree with unknown head"
        if e.get("dirty"):
            scope += " with uncommitted edits"
        elif edits is None:
            scope += ", uncommitted edits not checked: git status failed or took over 10 seconds"
        elif e.get("head"):
            scope = "clean " + scope
    print(secrets_hidden.hide(f"{t['id']}: scope: {scope}"), file=sys.stderr)
    print(secrets_hidden.hide(f"{t['id']}: {text}"), file=sys.stderr)
    return 0 if code == 0 else 1


BG_DIRECT = {"board", "team", "board.py", "team.py"}
UV_GLOBAL_VALUED = {"--cache-dir", "--color", "--allow-insecure-host", "--directory", "--project", "--config-file"}
UV_RUN_VALUED = UV_GLOBAL_VALUED | {
    "-p", "--python", "-w", "--with", "-i", "--index-url", "-f", "--find-links", "-P", "--upgrade-package",
    "-C", "--config-setting", "--extra", "--no-extra", "--group", "--no-group", "--only-group",
    "--no-editable-package", "--env-file", "--with-editable", "--with-requirements", "--package",
    "--python-platform", "--index", "--default-index", "--extra-index-url", "--index-strategy",
    "--keyring-provider", "--upgrade-group", "--resolution", "--prerelease", "--prerelease-package",
    "--fork-strategy", "--exclude-newer", "--exclude-newer-package", "--no-sources-package",
    "--reinstall-package", "--link-mode", "--config-settings-package", "--no-build-isolation-package",
    "--no-build-package", "--no-binary-package", "--refresh-package",
}
PYTHON_VALUED = {"-W", "-X", "--check-hash-based-pycs"}
PYTHON_SHORT_VALUED = re.compile(r"^-[bBdEhiIOPqRsStuvVx]+[WX]$")
PYTHON_SHORT_STOP = re.compile(r"^-[bBdEhiIOPqRsStuvVx]*([cm])$")


def _unwrap_uv_run(cmd: list[str]) -> list[str] | None:
    """Return the inner command launched by `uv ... run ...`, or None."""
    if not cmd or Path(cmd[0]).name != "uv":
        return None
    i = 1
    while i < len(cmd) and cmd[i].startswith("-") and cmd[i] != "--":
        i += 2 if cmd[i] in UV_GLOBAL_VALUED else 1
    if i >= len(cmd) or cmd[i] != "run":
        return None
    i += 1
    while i < len(cmd) and cmd[i].startswith("-") and cmd[i] != "--":
        i += 2 if cmd[i] in UV_RUN_VALUED else 1
    if i < len(cmd) and cmd[i] == "--":
        i += 1
    return cmd[i:] or None


def _wraps_board_or_team_shell(shell: str) -> bool:
    for cmd, _ in shell_commands.simple_commands(shell):
        if unwrapped := _unwrap_uv_run(cmd):
            if _wraps_board_or_team_shell(shlex.join(unwrapped)):
                return True
            continue
        name = Path(cmd[0]).name
        if name in BG_DIRECT:
            return True
        if name == "with-python" or name.startswith("python"):
            i = 1
            while i < len(cmd) and cmd[i].startswith("-") and cmd[i] != "--":
                opt = cmd[i]
                if m := PYTHON_SHORT_STOP.match(opt):
                    if m.group(1) == "m" and i + 1 < len(cmd) and cmd[i + 1] in ("board", "team"):
                        return True
                    # -c runs inline Python; skip scanning arbitrary source to avoid false positives
                    i = len(cmd)
                    break
                i += 2 if (opt in PYTHON_VALUED or PYTHON_SHORT_VALUED.match(opt)) else 1
            if i < len(cmd) and cmd[i] == "--":
                i += 1
            if i < len(cmd) and Path(cmd[i]).name in ("board.py", "team.py"):
                return True
    return False


def wraps_board_or_team(argv: list[str]) -> bool:
    """Whether `board bg`'s command runs `board` or `team` (directly, via uv run, python, or inside a shell)."""
    return _wraps_board_or_team_shell(argv[0] if len(argv) == 1 else shlex.join(argv))


def cmd_bg(run: Path, args: argparse.Namespace) -> int:
    """`bg ID COMMAND...`: run anything (a push, a review, tests) detached in the ticket's worktree or scratch,
    with no `ran` record; the seat gets a message with its exit code and log when it ends."""
    seat = seat_of(args, run)
    t = ticket(tickets_now(run), args.id)
    argv = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not argv:
        raise BoardError("say what to run: board bg ID -- COMMAND...")
    if wraps_board_or_team(argv):
        raise Refused("run board and team commands directly, never through board bg")
    if not t["worktree"] and not run_dir(t) and TICKET_ID.match(t["id"]):
        make_scratch(t["id"])
    where_ = must_run_dir(t)
    say_where(t["id"], where_)
    with using_directory(where_) as fd:
        return ran_in_background(run, seat, t["id"], argv, fd, where_)


def own_flags(command: list[str], run: str | None = None, seat: str | None = None,
              cwd: str | None = None) -> tuple[list[str], dict[str, str]]:
    """board's own --run/--seat (and `ran`'s --bg) that a `bg`/`ran` command swallowed: a group before the
    command, and one at its very end, as `git push` was handed them 4 times in one run (2026-12-19). A trailing
    value other than the `run`/`seat` in effect is the command's own, and stays in it. A relative path is
    read from `cwd`, the folder the line runs in (this process's, when None)."""

    def flag(i: int, ends: bool = False) -> tuple[str, str, int] | None:
        for name in ("run", "seat"):
            if command[i].startswith(f"--{name}="):
                return name, command[i].split("=", 1)[1], 1
            if command[i] == f"--{name}" and i + 1 < len(command) and not ends:
                return name, command[i + 1], 2
            if ends and i > 0 and command[i - 1] == f"--{name}":
                return name, command[i], 2
        return ("bg", "1", 1) if command[i] == "--bg" and not ends else None

    found: dict[str, str] = {}
    start = 0
    while start < len(command) and (f := flag(start)):
        found[f[0]] = f[1]
        start += f[2]
    end = len(command)
    effect = {"run": found.get("run", run), "seat": found.get("seat", seat)}
    while end > start and (f := flag(end - 1, ends=True)) and end - f[2] > start:
        name, value, width = f
        # a `$TEAM_SEAT` or `$TEAM_RUN`, unexpanded as the guard reads it, is read as the shell will read it
        value, now = os.path.expandvars(value), effect[name] and os.path.expandvars(effect[name])
        if now is None:
            found[name] = effect[name] = value
        elif value != now and "$" not in value + now:
            if name == "seat" or (Path(cwd or ".") / os.path.expanduser(value)).resolve() != (Path(cwd or ".") / os.path.expanduser(now)).resolve():
                break
        end -= width
    return command[start:end], found


def scratch_dir(tid: str) -> Path:
    """The ticket's scratch, $HOME/.cache/ID, there or not."""
    return Path.home() / ".cache" / tid


def make_scratch(tid: str) -> None:
    """Make the scratch `board bg` runs in: seats made it by hand 12 times in one run (2026-12-22)."""
    path = scratch_dir(tid)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as e:  # a file or a broken link is in its place, say
        raise BoardError(f"cannot make {path}: {e.strerror}")
    print(secrets_hidden.hide(
        f"{tid}: no worktree registered, so it runs in its scratch, made now: {path}. For work that needs a checkout:"
        f' `board note {tid} "<line>" --worktree <path>`'
    ))


def run_dir(t: dict[str, Any]) -> str | None:
    """Where `board ran` and `board bg` run: the ticket's worktree, else its scratch $HOME/.cache/ID,
    where a research ticket keeps its files (125 of 137 sessions had no worktree, 2026-12-15)."""
    scratch = scratch_dir(t["id"])
    return workdir(t) or (str(scratch) if scratch.is_dir() else None)


def must_run_dir(t: dict[str, Any]) -> str:
    """run_dir, or Refused naming both ways to give the ticket one."""
    if where_ := run_dir(t):
        return where_
    raise Refused(
        f"{t['id']} has no worktree or scratch on this machine:"
        f" `board note {t['id']} \"<line>\" --worktree <path>`, or `mkdir -p $HOME/.cache/{t['id']}`"
    )


def say_where(tid: str, where_: str) -> None:
    """Say so when `ran` or `bg` was typed in a folder below the one it runs in: three runs typed in a
    subfolder passed with no test in them (2026-12-22)."""
    with contextlib.suppress(OSError):  # the folder it was typed in may be gone
        here, root = Path.cwd().resolve(), Path(where_).resolve()
        if root in here.parents:
            sub = shlex.quote(str(here.relative_to(root)))
            print(secrets_hidden.hide(f"{tid}: runs in {root}, not in the folder you typed it in:"
                                      f" put `cd {sub} &&` in the command"), file=sys.stderr)


# The longest command a `board bg` end message repeats: 80 of a run's 475 board messages passed team.MAX_LINE
# with the whole command in them, and went to a file the seat had to open for an exit code (2026-12-22)
BG_SHOWN = 200
# 2026-12-29: unbounded pre-run git status in `board bg` stalled 34 minutes on a 1.4 GB index
GIT_STATUS_TIMEOUT = 10
_BG_GIT_PROBE = (
    "import os, signal, subprocess, sys\n"
    "t = float(sys.argv[1])\n"
    "def run(argv):\n"
    "    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}\n"  # as in ask()
    "    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True, env=env) as p:\n"
    "        try:\n"
    "            out, _ = p.communicate(timeout=t)\n"
    "            return p.returncode, out, False\n"
    "        except subprocess.TimeoutExpired:\n"
    "            try: os.killpg(p.pid, signal.SIGKILL)\n"
    "            except OSError: p.kill()\n"
    "            p.wait()\n"
    "            return 1, '', True\n"
    "try:\n"
    "    rc, out, _ = run(['git', 'rev-parse', '--short', 'HEAD'])\n"
    "    head = out.strip() if rc == 0 else ''\n"
    "    if not head:\n"
    "        print('unknown'); raise SystemExit\n"
    "    rc, out, timed = run(['git', 'status', '--porcelain', '--untracked-files=normal'])\n"
    "except OSError:\n"
    "    print('unknown'); raise SystemExit\n"
    "if timed:\n"
    "    print(f'{head} (git status timed out)')\n"
    "elif rc != 0:\n"
    "    print(f'{head} (git status failed)')\n"
    "elif out.strip():\n"
    "    print(f'{head} with uncommitted edits')\n"
    "else:\n"
    "    print(head)\n"
)


def ran_in_background(run: Path, seat: str, tid: str, argv: list[str], fd: int, bg: str | None = None) -> int:
    """`ran --bg`: the same `ran`, detached, its output in RUN/ran/ID-<UTC>.log; when it ends, the seat
    gets a message saying whether it passed, and the log, so it ends its turn instead of polling.
    `bg`, a worktree: `board bg`, the command run there as it is, with no `ran` record, its log
    RUN/ran/ID+bg-<UTC>.log, and the message names its exit code."""
    if holds.running(run, {tid}):
        print(
            secrets_hidden.hide(f"{tid}: warning: another background job is already running for this ticket"),
            file=sys.stderr,
        )
    logs = run / "ran"
    logs.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")  # one log per launch, even two in a second
    log = logs / f"{tid}{'+bg' if bg else ''}-{stamp}.log"  # an id has no +, so holds.py reads it back
    here = Path(__file__).resolve().parent
    send = [sys.executable, str(here / "team.py"), "--run", str(run), "send", seat, "--when-idle", "--from", "board"]
    if bg:
        shell = argv[0] if len(argv) == 1 else shlex.join(argv)  # one quoted string is a shell line
        # the commit it ran on, which a seat quoting a pass names: checks were claimed on heads they never ran on (2026-12-13)
        probe = shlex.join([sys.executable, "-I", "-c", _BG_GIT_PROBE, str(GIT_STATUS_TIMEOUT)])
        at = f"at=$({probe} 2>/dev/null) || at=unknown; [[ -n $at ]] || at=unknown"
        cmd = f"at=unknown; cd {shlex.quote(bg)} && {{ {at}; }} && bash -o pipefail -c {shlex.quote(shell)}"
        shown = secrets_hidden.hide(" ".join(shell.split()))  # a key the shell put in it stays out of the message
        shown = shown if len(shown) <= BG_SHOWN else shown[:BG_SHOWN] + "…"  # cut once hidden: half a key looks like none
        said = shlex.quote(f"{tid}: `{shown}` ended, exit ") + '"$code"' + shlex.quote(", on ") + '"$at"' + shlex.quote(f" — log {log}")
        how = ":"
    else:
        cmd = shlex.join([sys.executable, str(here / "board.py"), "--run", str(run), "--seat", seat, "ran", tid, "--", *argv])
        said = shlex.quote(f"{tid}: the real run ") + '"$how"' + shlex.quote(secrets_hidden.hide(f" log {log}"))
        how = "how='passed, see scope in'; [[ $code == 0 ]] || how='did not pass, or was not recorded: the log says which —'"
    line = f"{cmd} >{shlex.quote(str(log))} 2>&1; code=$?; {how}; {shlex.join(send)} {said}"
    try:
        proc = subprocess.Popen(
            ["bash", "-c", line],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            pass_fds=(fd,),
            env=child_env(run, seat),
        )
    except OSError as e:
        raise BoardError(f"cannot run bash: {e.strerror}")
    print(secrets_hidden.hide(f"{tid}: running in the background (pgid {proc.pid}); log {log}. End your turn: a message says when it ends."))
    return 0


def worktree_identity(path: str | Path | None) -> list[int] | None:
    """A linked tree's .git file survives edits but is replaced when the checkout is recreated."""
    if path:
        marker = Path(path) / ".git"
        try:
            if marker.is_file():
                info = marker.lstat()
                return [info.st_dev, info.st_ino, info.st_ctime_ns]
        except OSError:
            pass
    return None


def cleanup_due(t: dict[str, Any]) -> bool:
    """An outcome ties the worktree to this attempt even after a squash merge."""
    o = t["outcome"]
    return bool(
        t["state"] == "done" and merged_pr(t) and t["worktree"]
        and o.get("merged_tree") == t["worktree"] and o.get("merged_branch") and o.get("head")
        and o.get("for_seat") == t["owner"] and o.get("attempt") == t["reopens"] and o.get("tree_identity")
    )


def remind_cleanup(t: dict[str, Any]) -> None:
    if cleanup_due(t) and workdir(t):
        print(f"{t['owner']}: if you created this tree, save needed output, run board worktree-rm {t['id']} "
              f"from the root checkout. Report only a tree you kept, and why: {t['worktree']}.")


def ungraded(t: dict[str, Any]) -> bool:
    """Whether nobody has given the parts of `t`'s work letters; a chief's own ticket is not graded."""
    return bool(t["owner"]) and t["owner"] not in (*chiefs(), *t["graded"])


def remind_grade(seat: str, t: dict[str, Any]) -> None:
    if seat in chiefs() and ungraded(t):
        print(f'{t["id"]}: now grade {t["owner"]}\'s work, each part it touched: board grade {t["id"]} "<what happened>" '
              '--work "<type, from board work>" --part "<part>: <A-F>, <why>" --part ... --difficulty "<how hard>" '
              '--strengths "<...>" --weaknesses "<...>"')


def default_base(root: str | Path) -> str:
    """The remote's default branch as last fetched: what origin/HEAD names, or origin/main when it names nothing
    that is still there (a renamed default branch, once pruned, leaves it dangling)."""
    if not git(root, "rev-parse", "--verify", "--quiet", "origin/HEAD"):
        return "origin/main"
    return git(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD") or "origin/HEAD"


def on_default(root: Path, commit: str) -> bool:
    """Whether `commit` is on the remote's default branch as last fetched (origin/main in a clone that names none)."""
    return git(root, "merge-base", "--is-ancestor", commit, default_base(root)) is not None


def preserved_detached(root: Path, commit: str, merged_heads: set[str]) -> bool:
    """Whether detached `commit` matches a merged ticket's outcome head on the board or is under refs/remotes/origin/."""
    return bool(commit) and (
        commit in merged_heads
        or bool(git(root, "for-each-ref", "--contains", commit, "refs/remotes/origin/"))
    )


def cmd_worktree_rm(run: Path, args: argparse.Namespace) -> int:
    """The owner's explicit release of the worktree, including its ignored output. Keep the branch. The
    ticket is done, and its PR merged at the tree's commit, or it never had one and the commit is on the
    remote's default branch (or, for a detached checkout, matches a merged ticket's recorded outcome head
    or `refs/remotes/origin/`), so nothing of the tree's own is lost. The main checkout is read from the
    tree, so it runs from any folder outside it, also for a repository inside another; with the tree
    already gone, the current folder has to be that checkout."""
    seat = seat_of(args, run)
    root = here = Path.cwd()
    if any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")):
        raise Refused("clear inherited Git directory and index overrides before cleanup")
    if not run.is_dir():
        raise BoardError(f"run folder {run} is missing; start the run first")

    def linked() -> dict[Path, dict[str, str]]:
        # NULs keep even a path with a newline from introducing another record.
        listing = git(root, "worktree", "list", "--porcelain", "-z")
        if not listing:
            raise Refused("run worktree-rm from the root checkout")
        rows = [dict(field.partition(" ")[::2] for field in block.split("\0"))
                for block in listing.rstrip("\0").split("\0\0")]
        if rows[0]["worktree"] != str(root) or "bare" in rows[0]:
            raise Refused("run worktree-rm from the root checkout")
        return {Path(row["worktree"]): row for row in rows[1:]}

    def check_board(
        events: list[dict[str, Any]], tickets: dict[str, dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None, Path, set[str]] | None:
        t = ticket(tickets, args.id)
        if not t["worktree"] and any(str(e["id"]) == t["id"] and e.get("worktree_gone") for e in events):
            return None  # asked for again
        # the orchestrator may remove a merged tree whose creator is gone, or from an earlier run, under every check
        # below: none could while a lane ran out of disk (2026-12-19)
        chief, o = seat in chiefs(), t["outcome"]
        mine = seat == t["owner"] and (not o or ours(o, store.store_for(run).run_id))
        may = f"the orchestrator runs `board worktree-rm {args.id}`"
        if (
            (mine or chief)
            and o
            and merged_pr(t)
            and t["worktree"]
            and o.get("merged_tree") == t["worktree"]
            and o.get("for_seat") == t["owner"]
            and o.get("attempt") == t["reopens"]
            and not o.get("tree_identity")
            and (Path(t["worktree"]) / ".git").is_dir()
        ):
            wt = Path(t["worktree"]).resolve()
            hint = (
                f"; remove it with `board scratch-rm {args.id}`"
                if wt.is_relative_to(scratch_dir(t["id"]).resolve())
                else ""
            )
            raise Refused(
                f"{args.id}: {t['worktree']} is a standalone clone, not a linked git worktree{hint}"
            )
        if (mine or chief) and t["state"] != "done" and cleanup_due(t | {"state": "done"}):
            raise Refused(f"{args.id} is not done: nothing removed. First: `board done {args.id}`")
        if not (mine or chief) or (o and not cleanup_due(t)):
            raise Refused(f"{args.id}: only its owner or the orchestrator can remove the registered tree after done and a merged outcome"
                          + ("" if mine or chief else f"; {may}"))
        if not o and (t["state"] != "done" or t["pr"] or not t["worktree"]):  # no merge to compare with: see on_default below
            if not t["worktree"]:
                raise Refused(f"{args.id} has no worktree on the board: nothing removed")
            if t["pr"]:
                step = f"once PR {t['pr']} merges, the orchestrator runs `board outcome {args.id}`"
            elif chief:
                step = f"`board done {args.id}`"
            else:
                step = f"`board put {args.id} --done` (or ask the orchestrator to run `board done {args.id}`)"
            raise Refused(f"{args.id} has no merged outcome or is not done: nothing removed. First: {step}")
        # The first registration since removal owns this checkout. A handoff keeps it,
        # while a new checkout on a reopened ticket can reuse the same path.
        first = None
        for e in reversed(events):
            if str(e["id"]) != t["id"]:
                continue
            if e.get("worktree_gone"):
                break
            if e.get("worktree") == t["worktree"]:
                first = e
        if not chief and (not first or first.get("by") != seat or not ours(first, store.store_for(run).run_id)):
            raise Refused(f"{args.id}: keep the inherited worktree; you did not register it in this run; {may}")
        path = Path(t["worktree"])
        if here.is_relative_to(path):
            raise Refused(f"run worktree-rm from the root checkout, not from inside {path}")
        for other in tickets.values():
            if other["state"] != "done" and other["worktree"] and Path(other["worktree"]).resolve().is_relative_to(path):
                raise Refused(f"{other['id']} still uses {path}")
        merged_heads = {
            m["head"]
            for other in tickets.values()
            for m in other["merged_prs"].values()
            if m.get("head")
        }
        return t, o, first, path, merged_heads

    def read_state() -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None, Path, set[str]] | None:
        with locked(run):
            if ended_marker(run).exists():
                raise Refused("the team has ended (`board left --end` ran): the board takes no more changes")
            events, bad = read_events(run)
            if bad:
                raise Refused("cannot clean up on an unreadable board")
            return check_board(events, fold(events))

    state = read_state()
    if state is None:
        print(f"{args.id}: its worktree was already removed")
        return 0
    t, o, first, path, _ = state

    if not os.path.lexists(path):
        # A full store can lose the receipt after Git succeeds. A retry verifies both absences
        # and the branch we kept (with no PR, that this run registered the tree, so it was on this machine)
        # before clearing the board path, without another deletion.
        def finish(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
            events, bad = read_events(run)
            if bad:
                raise Refused("cannot clean up on an unreadable board")
            checked = check_board(events, tickets)
            if checked is None:
                return []
            _, o2, first2, path2, _ = checked
            branch2 = "refs/heads/" + o2["merged_branch"] if o2 else None
            trees = linked()
            if trees.get(path2) is None and not os.path.lexists(path2) and (
                git(root, "rev-parse", "--verify", branch2) == o2["head"]
                if o2
                else first2 and ours(first2, store.store_for(run).run_id)
            ):
                return [event(seat, "note", args.id, worktree_gone=True, text=f"verified {path2} already removed from disk and git worktree list")]
            raise Refused(f"{path2} must be an unlocked linked worktree of {root}")

        try:
            receipts = change(run, finish)
        except (BoardError, pg.PgError, OSError) as e:
            raise BoardError(f"{e}; check the board and retry worktree-rm {args.id} if the path is still recorded") from e
        print(f"{args.id}: {receipts[0]['text'] if receipts else 'its worktree was already removed'}")
        return 0

    if not path.is_dir():
        linked()
        raise Refused(f"{path} must be an unlocked linked worktree of {root}")
    locked_path = path
    with using_directory(locked_path, removing=True):
        # Re-verify board preconditions under the exclusive directory lock, then release the board lock
        # before clean checks and `git worktree remove` (118s lock freeze, 2026-12-26).
        state = read_state()
        if state is None:
            print(f"{args.id}: its worktree was already removed")
            return 0
        t, o, first, path, merged_heads = state
        if path != locked_path:
            raise Refused(f"{args.id}: its worktree changed to {path}; retry `board worktree-rm {args.id}`")
        branch = "refs/heads/" + o["merged_branch"] if o else None
        if listing := path.is_dir() and git(path, "worktree", "list", "--porcelain", "-z"):
            root = Path(listing.split("\0", 1)[0].removeprefix("worktree "))
        trees = linked()
        row = trees.get(path)
        if not row or path.resolve() != path or not path.is_dir() or "locked" in row or "prunable" in row:
            raise Refused(f"{path} must be an unlocked linked worktree of {root}")
        if run.resolve().is_relative_to(path) or any(p != path and p.is_relative_to(path) for p in trees):
            raise Refused(f"{path} contains the run or another worktree")
        # any seat's server keeps the tree: one from an earlier owner, or an earlier run
        if holds.left_running(str(path), None, run):
            raise Refused(f"stop the servers in {path} first")
        if not o and not (
            on_default(root, row["HEAD"])
            or ("branch" not in row and preserved_detached(root, row["HEAD"], merged_heads))
        ):
            raise Refused(f"keep {path}: its commit {row['HEAD'][:10]} is not on the remote's default branch")
        if (o and (row.get("HEAD") != o["head"] or row.get("branch") != branch or worktree_identity(path) != o["tree_identity"])
                or git(path, "rev-parse", "--show-toplevel") != str(path)
                or git(path, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none") != ""
                or linked().get(path) != row):
            raise Refused(f"keep {path}: expected a clean checkout" + (f" of PR {t['pr']} at {o['head']}" if o else ""))
        if git(root, "worktree", "remove", "--", str(path)) is None:
            raise Refused(f"Git refused to remove {path}; inspect it and keep the worktree")
    if os.path.lexists(path) or path in linked():
        raise BoardError(f"could not verify removal of {path}")
    def record_gone(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        cur = tickets.get(t["id"])
        if cur is None or (cur["reopens"], cur["worktree"]) != (t["reopens"], t["worktree"]):
            return []
        return [event(seat, "note", args.id, worktree_gone=True, text=f"removed {path} from disk and git worktree list")]

    try:
        receipts = change(run, record_gone)
    except (BoardError, pg.PgError, OSError) as e:
        raise BoardError(f"{e}; check the board and retry worktree-rm {args.id} if the path is still recorded") from e
    print(f"{args.id}: {receipts[0]['text'] if receipts else f'removed {path} from disk and git worktree list'}")
    return 0


def cmd_scratch_rm(run: Path, args: argparse.Namespace) -> int:
    """`scratch-rm ID`: delete $HOME/.cache/ID, the ticket's scratch, for any CLI (Codex refuses `rm -rf`).
    ID is a ticket on the board, in its exact case."""
    if args.id not in tickets_now(run) or not TICKET_ID.match(args.id):
        raise Refused(f"{args.id} is no ticket on the board (its id, exact case): nothing removed")
    path = scratch_dir(args.id)
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    else:
        print(f"{path}: nothing there")
        return 0
    print(f"removed {path}")
    return 0


def cmd_norun(run: Path, args: argparse.Namespace) -> int:
    """`norun ID WHY`: the orchestrator says nothing in this ticket can be run."""
    seat = seat_of(args, run)
    chief(seat, "says a ticket has nothing to run")
    why = one_line(args.why, "why")
    ticket(tickets_now(run), args.id)
    change(run, lambda _: [event(seat, "ran", args.id, text=f"nothing to run: {why}")])
    print(f"{args.id}: nothing to run ({why})")
    return 0


def cmd_hold(run: Path, args: argparse.Namespace) -> int:
    """`hold SEAT WHY`: stop a seat; it ships nothing until it is released."""
    seat = seat_of(args, run)
    chief(seat, "stops a seat")
    why = one_line(args.why, "why")
    agents = roster(run)
    if agents and args.to not in agents:
        raise BoardError(f"{args.to!r} is not a seat of this run")
    change(run, lambda _: [event(seat, "hold", NO_TICKET, rule="stop", for_seat=args.to, text=why)])
    print(
        secrets_hidden.hide(
            f"{args.to}: held ({why}) — edits, commits and pushes are blocked until `board release {args.to}`"
        )
    )
    return 0


def cmd_release(run: Path, args: argparse.Namespace) -> int:
    """`release SEAT WHY`: end every hold a seat is under. Only the person releases the orchestrator."""
    seat = seat_of(args, run)
    chief(seat, "releases a seat")
    why = one_line(args.why, "why")
    if args.to == "orchestrator" and seat != human.seat():
        raise Refused(f"only {human.name()} releases the orchestrator")
    if args.to not in holds_now(run, read_events(run)[0]):
        raise Refused(f"{args.to} is not held")
    change(run, lambda _: [event(seat, "release", NO_TICKET, for_seat=args.to, text=why)])
    print(f"{args.to}: released ({why})")
    return 0


def every_mistake(events: list[dict[str, Any]], struck: bool = False) -> list[dict[str, Any]]:
    """The mistakes the second AI (checker.py) called out in all the team's runs and nobody struck, or
    with `struck` the struck ones too, each with its `struck` reason.
    Each one's `n` is its place among its run's, so striking one renumbers none; `told` is whether its
    seat has heard of it, `lead` whether the orchestrator has, `answer` what the seat said, and `times`
    how often it had then made one of the kind in that run."""

    def at(op: str) -> dict[tuple[Any, Any], Any]:
        return {(e.get("run_id"), e.get("n")): e["text"] for e in events if e["op"] == op}

    gone, answers = at("wrong"), at("answer")
    told: dict[tuple[Any, Any], set[str]] = {}
    for e in events:
        if e["op"] == "told":
            told.setdefault((e.get("run_id"), e.get("n")), set()).add(str(e["for_seat"]))
    out, count, made = [], Counter(), Counter()
    for e in (e for e in events if e["op"] == "mistake"):
        of = e.get("run_id")
        count[of] += 1
        key = (of, n := count[of])
        if key not in gone:
            made[kind := (of, e["for_seat"], e["kind"])] += 1
            who = told.get(key, set())
            heard = {"told": e["for_seat"] in who, "lead": bool(who - {e["for_seat"]})}
            out.append(e | heard | {"n": n, "answer": answers.get(key), "times": made[kind]})
        elif struck:
            out.append(e | {"n": n, "answer": answers.get(key), "struck": gone[key]})
    return secrets_hidden.hide(out)


def mistakes(run: Path, events: list[dict[str, Any]], struck: bool = False) -> list[dict[str, Any]]:
    """Those of one run."""
    return [m for m in every_mistake(events, struck) if ours(m, store.store_for(run).run_id)]


def lessons(events: list[dict[str, Any]], seat: str, run_id: str | None = None) -> list[str]:
    """What the team has got wrong in all its runs, for a session of `seat` that starts: a line a kind,
    with the last of it; then one line of the kinds `seat` itself was called out for more than once
    in run `run_id`."""
    called = every_mistake(events)
    times = Counter(m["kind"] for m in called)
    last = {m["kind"]: m for m in called}
    out = [
        f"{kind} ({plural(times[kind], 'time')}, last by {'you' if m['for_seat'] == seat else m['for_seat']}): "
        + " ".join(f"{m['what']} Instead: {m.get('fix', '')}".split())
        for kind, m in last.items()
    ]
    own = [m for m in called if m["for_seat"] == seat and ours(m, run_id)]
    mine, latest = Counter(m["kind"] for m in own), {m["kind"]: m for m in own}
    again = [
        f"{kind} ({plural(n, 'time')}): " + " ".join(f"{latest[kind]['what']} Instead: {latest[kind].get('fix', '')}".split())
        for kind, n in mine.items() if n > 1
    ]
    return out + (["yours this run: " + "; ".join(again)] if again else [])


def mistake(run: Path, n: int) -> dict[str, Any]:
    m = next((m for m in mistakes(run, read_events(run)[0]) if m["n"] == n), None)
    if m is None:
        raise Refused(f"there is no mistake {n}; the board lists them")
    return m


def cmd_answer(run: Path, args: argparse.Namespace) -> int:
    """`answer N TEXT`: a seat says what it did about a mistake it was told of, or why it is none."""
    seat = seat_of(args, run)
    text = kept(run, args.text, "answer", f"mistake-{args.n}", FINDING_LIMIT)
    if (to := mistake(run, args.n)["for_seat"]) != seat:
        raise Refused(f"mistake {args.n} is {to}'s to answer")
    change(run, lambda _: [event(seat, "answer", NO_TICKET, n=args.n, for_seat=seat, text=text)])
    print(f"mistake {args.n} answered: {text}")
    return 0


def cmd_wrong(run: Path, args: argparse.Namespace) -> int:
    """`wrong N WHY`: strike a mistake the second AI got wrong."""
    seat = seat_of(args, run)
    chief(seat, "strikes a mistake")
    why = one_line(args.why, "why")
    to = str(mistake(run, args.n)["for_seat"])
    if to == seat:
        raise Refused(f"mistake {args.n} is {seat}'s own: only {human.name()} strikes it")
    text = f"mistake {args.n} struck: {why}"
    change(run, lambda _: [event(seat, "wrong", NO_TICKET, n=args.n, for_seat=to, text=text)])
    print(f"mistake {args.n} ({to}) struck: {why}")
    return 0


def cmd_put(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    repo = repo_of(args)
    text = kept(run, args.note, "note", args.id) if args.note else None

    def in_review(t: dict[str, Any]) -> bool:
        """Whether its PR moved it to review already (`note --pr`); refused when `seat` may not put it."""
        if t["state"] == "review" and (seat == t["owner"] or seat in chiefs()):
            return True
        if t["state"] != "taken":
            if t["state"] in BLOCKED:
                raise Refused(f"{t['id']} is {t['state']}; run board reopen {t['id']} '<why>' first, then take it")
            raise Refused(f"{t['id']} is {t['state']}; only a taken ticket is put back")
        holder_or_chief(seat, t, "put it back")
        return False

    held = ticket(tickets_now(run), args.id)
    in_review(held)  # before the checks below, which hold the ticket's seat
    must_be_down(run, seat, held)
    if args.done:
        must_have_run(run, seat, held, args.pr or held["pr"])

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        if repo and t.get("repo") and t["repo"].lower() != repo.lower():
            chief(seat, "change a ticket's repo")
        rec_repo = repo or (origin_repo(workdir(t)) if args.pr is not None and not t.get("repo") else None)
        if in_review(t):
            if args.done:
                return [event(seat, "done", t["id"], text=text, pr=args.pr, repo=rec_repo)]
            return [event(seat, "note", t["id"], text=text or OP_TEXT["put"], pr=args.pr, repo=rec_repo)]
        return [event(seat, "put", t["id"], text=text, done=args.done, pr=args.pr, repo=rec_repo)]

    change(run, build)
    if not args.done:
        warn_run(held)
    print(
        f"{args.id}: {'done' if args.done else 'in review'}, {seat} is free to take the next one"
    )
    if args.done:
        remind_cleanup(tickets_now(run)[args.id])
    return 0


def cmd_drop(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    why = one_line(args.why, "why")

    def may_drop(t: dict[str, Any]) -> None:
        if t["state"] != "taken":
            raise Refused(f"{t['id']} is {t['state']}; only a taken ticket is dropped")
        holder_or_chief(seat, t, "drop it")

    held = ticket(tickets_now(run), args.id)
    may_drop(held)  # before must_be_down, which holds the ticket's seat
    must_be_down(run, seat, held)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        may_drop(t)
        return [event(seat, "drop", t["id"], text=why)]

    change(run, build)
    print(f"{args.id}: back to open ({why})")
    return 0


def cmd_block(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    why = kept(run, args.why, "why", args.id)
    if args.keep and not args.human:
        raise BoardError("--keep goes with --human: a question its seat works on through")
    held = ticket(tickets_now(run), args.id)
    if held["state"] == "taken" and not args.keep:  # a seat that keeps working keeps what it runs
        holder_or_chief(seat, held, "block it")  # before must_be_down, which holds its seat
        must_be_down(run, seat, held)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        if args.keep and t["state"] != "taken":
            raise Refused(f"{t['id']} is {t['state']}; --keep leaves only a taken ticket as it is")
        if t["state"] == "taken":
            holder_or_chief(seat, t, "block it")
        elif t["state"] == "open":
            if seat not in chiefs():
                raise Refused(
                    f"{t['id']} is open; only the orchestrator blocks an open ticket"
                )
        elif t["state"] in ("review", "blocked"):  # on a blocked one, the new reason replaces the old
            owner_or_chief(seat, t, "block it")
        elif t["state"] == "waiting" and args.human:  # a new question for the person replaces the old
            chief(seat, "changes a question")
        else:
            raise Refused(
                f"{t['id']} is {t['state']}; only a taken, in-review, open or blocked ticket is blocked"
            )
        return [event(seat, "block", t["id"], text=why, human=args.human, keep=args.keep)]

    change(run, build)
    if args.keep:
        print(f"{args.id}: still taken, its question waits on {human.name()} ({why})")
        return 0
    print(f"{args.id}: {'waiting on ' + human.name() if args.human else 'blocked'} ({why})")
    return 0


def cmd_done(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    text = kept(run, args.note, "note", args.id) if args.note else None
    held = ticket(tickets_now(run), args.id)
    if held["state"] != "done":
        owner_or_chief(seat, held, "close it")  # before the checks that hold its seat
        must_be_down(run, seat, held)
        must_have_run(run, seat, held, held["pr"])

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        if t["state"] == "done":
            raise Refused(f"{t['id']} is already done")
        owner_or_chief(seat, t, "close it")
        return [event(seat, "done", t["id"], text=text)]

    change(run, build)
    print(f"{args.id}: done")
    t = tickets_now(run)[args.id]
    if not t["pr"]:  # a PR's reminder comes with its outcome
        remind_grade(seat, t)
    remind_cleanup(t)
    return 0


def cmd_reopen(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    why = one_line(args.why, "why")
    cause = "defect" if args.defect else "other"  # an event from before causes has none: a defect

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        if t["state"] in ("open", "taken"):
            raise Refused(f"{t['id']} is {t['state']}; nothing to reopen")
        owner_or_chief(seat, t, "reopen it")
        if (wt := t.get("worktree")) and Path(wt).is_dir():
            with using_directory(wt):
                pass
        return [event(seat, "reopen", t["id"], text=why, cause=cause)]

    change(run, build)
    print(f"{args.id}: open again")
    return 0


def on_board(tid: str | None, tickets: dict[str, dict[str, Any]]) -> str | None:
    """`tid` when it names a ticket on the board (None passes through), else BoardError."""
    if tid is not None and tid not in tickets:
        raise BoardError(f"no ticket {tid!r} on the board")
    return tid


def put_back(t: dict[str, Any], what: str, also: tuple[str, ...] = ()) -> dict[str, Any]:
    """`t` when a seat put it back (in review or done) or it is in a state of `also`, else Refused."""
    if not t["owner"]:
        raise Refused(f"{t['id']}: no seat put it back in this run, so there is no grade to record; say so in its handoff")
    if t["state"] not in ("review", "done", *also):
        raise Refused(f"{t['id']} is {t['state']}; {what} once it is put back")
    return t


def chief(seat: str, what: str) -> None:
    """Refused unless `seat` is the orchestrator or the person; `what` ends the refusal."""
    if seat not in chiefs():
        raise Refused(f"only the orchestrator or {human.name()} {what}")


def repo_of(args: argparse.Namespace) -> str | None:
    """--repo when it is OWNER/NAME, None when it was not given, else BoardError."""
    repo = getattr(args, "repo", None)
    if repo is not None and not REPO.match(repo):
        raise BoardError(f"--repo {repo!r} is not OWNER/NAME")
    return repo


def origin_repo(cwd: str | None) -> str | None:
    """OWNER/NAME of `cwd`'s `origin` remote when that is the only repo its remotes name, else None: a
    fork's PR may be in `origin` or in `upstream`."""
    url = git(cwd, "remote", "get-url", "origin") if cwd else None
    if not url or len(remotes(cwd)) != 1:
        return None
    m = re.search(r"(?<!file)(?:://|@)\S*?[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url.strip())
    return m.group(1) if m and REPO.match(m.group(1)) else None


def workdir(t: dict[str, Any]) -> str | None:
    """The ticket's worktree when it is still on this machine: gh reads the repo from it."""
    return t["worktree"] if t["worktree"] and Path(t["worktree"]).is_dir() else None


def repos_of(t: dict[str, Any]) -> frozenset[str]:
    """The repos (owner/name) of the ticket: its recorded `repo` and those the remotes of its worktree
    name, so a wrong `--repo` never takes it out of its own repo's checks; none when neither is known."""
    return remotes(workdir(t)) | ({str(t["repo"]).lower()} if t.get("repo") else set())


def remotes(cwd: str | None) -> frozenset[str]:
    """The repos (owner/name) the git remotes of folder `cwd` name: origin, upstream and any other."""
    urls = (git(cwd, "remote", "-v") or "") if cwd else ""
    found = re.findall(r"(?<!file)(?:://|@)\S*?[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?\s", urls)
    return frozenset(r.lower() for r in found)


@functools.lru_cache(maxsize=None)
def current_name(repo: str) -> str:
    """The name GitHub has now for `repo` (owner/name), which it follows through a rename; the one given
    when it does not answer."""
    said = ask(["gh", "repo", "view", repo, "--json", "nameWithOwner", "--jq", ".nameWithOwner"], timeout=20)
    return (said or "").strip().lower() or repo


def in_repo(t: dict[str, Any], repo: str | None) -> bool:
    """Whether the ticket's PR may be in `repo` (OWNER/NAME): PR numbers repeat across repos. One
    whose repos are unknown may be in any. A remote can still have the name a repo had before a rename,
    so GitHub is asked for its current one when no remote has the name given."""
    mine = repos_of(t)
    if not repo or not mine:
        return True
    want = "/".join(repo.lower().split("/")[-2:])  # past a host
    return want in mine or any(current_name(r) == want for r in mine)


def gh_graphql(
    variables: dict[str, Any], cwd: str | None, repo: str | None, query: str = PR_QUERY
) -> dict[str, Any]:
    """One `gh api graphql` read of `query`; gh fills {owner} and {repo} from `repo`, else from the
    git remote of `cwd`, else from the GH_REPO this process has."""
    argv = ["gh", "api", "graphql", "--include", "-f", f"query={query}"]
    argv += ["-F", "owner={owner}", "-F", "name={repo}"]
    # -F types the number; -f keeps a cursor a plain string
    for k, v in variables.items():
        argv += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    env = {k: v for k, v in os.environ.items() if k != "GH_REPO" or not cwd}  # gh reads it before cwd
    env |= {"GH_REPO": repo} if repo else {}
    try:
        r = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            check=False,
            cwd=cwd,
            env=env,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise BoardError(f"cannot run gh: {e}")
    heads, body = "", r.stdout
    if body.startswith("HTTP/"):
        parts = re.split(r"\r?\n\r?\n", body, maxsplit=1)
        heads, body = parts[0], parts[1] if len(parts) == 2 else ""
    if r.returncode != 0:
        errors: list[str] = []
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            for e in parsed.get("errors") or []:
                if isinstance(e, dict):
                    errors.append(" ".join(str(e.get(k) or "") for k in ("type", "message")).strip())
            if parsed.get("message"):
                errors.append(str(parsed["message"]))
        detail = r.stderr.strip() or "\n".join(x for x in errors if x) or body.strip() or r.stdout.strip()
        signal = "\n".join([r.stderr, *errors])
        if re.search(r"rate limit|RATE_LIMITED", signal, re.IGNORECASE):
            def header(name: str) -> str | None:
                m = re.search(rf"(?im)^{re.escape(name)}:\s*([^\r\n]+)", heads)
                return m.group(1).strip() if m else None
            remaining, retry, reset = header("x-ratelimit-remaining"), header("retry-after"), header("x-ratelimit-reset")
            if remaining == "0" and not re.search(r"secondary rate limit", signal, re.IGNORECASE):
                when = ""
                if reset and reset.isdigit():
                    stamp = datetime.fromtimestamp(int(reset), UTC)
                    when = f"; it resets at {stamp.strftime('%Y-%m-%d %H:%M:%S')} UTC"
                raise BoardError(f"GitHub GraphQL rate limit is used up{when}")
            extra = f"; Retry-After: {retry}" if retry else ""
            raise BoardError(f"GitHub rate limit: {detail[:240]}{extra}")
        raise BoardError(f"gh could not read the PR: {detail[:300]}")
    try:
        return json.loads(body)
    except ValueError:
        raise BoardError("gh answered with something that is not JSON")


def sized(path: str) -> bool:
    """Whether a changed file's lines count toward a PR's size: test files and lockfiles do not."""
    return not (TEST_PATH.search(path) or path.rsplit("/", 1)[-1] in LOCKFILES)


def pr_facts(pr: int, cwd: str | None, repo: str | None) -> dict[str, Any]:
    """Whether PR `pr` merged, its review rounds (the distinct commits its reviews landed on) and its
    changed lines outside tests and lockfiles, read page by page until both lists end."""
    if cwd is None and not (repo or os.environ.get("GH_REPO")):
        # gh would read the repo of whatever directory this runs in: a PR of the same number
        # there would be scored against this ticket
        raise BoardError(
            f"PR {pr}: the ticket's worktree is not on this machine; pass --repo OWNER/NAME "
            "or set GH_REPO"
        )
    heads: set[str] = set()
    files: dict[str, int] = {}
    cursors: dict[str, str] = {}
    while True:
        got = gh_graphql({"number": pr, **cursors}, cwd, repo)
        p = ((got.get("data") or {}).get("repository") or {}).get("pullRequest")
        if not p:
            raise BoardError(f"GitHub has no PR {pr} in that repo")
        heads |= {n["commit"]["oid"] for n in p["reviews"]["nodes"] if n.get("commit")}
        files |= {
            n["path"]: n["additions"] + n["deletions"] for n in p["files"]["nodes"]
        }
        more = False
        for key in ("reviews", "files"):
            info = p[key]["pageInfo"]
            cursors |= {key: info["endCursor"]} if info["endCursor"] else {}
            more = more or info["hasNextPage"]
        if not more:
            lines = sum(n for path, n in files.items() if sized(path))
            return {
                "merged": bool(p["merged"]),
                "rounds": len(heads),
                "lines": lines,
                "head": p.get("headRefOid"),
                "branch": p.get("headRefName"),
            }


def outcome_event(
    seat: str,
    t: dict[str, Any],
    pr: int,
    facts: dict[str, Any],
    parent: str | None,
    repo: str | None = None,
) -> dict[str, Any]:
    """The merged PR's facts, credited to the seat that put the ticket back and its model then."""
    return event(
        seat,
        "outcome",
        t["id"],
        # the grade's count (rounds_of); `rounds` stays GitHub's
        text=f"PR {pr} merged: {plural(max(1 + len(recorded(t, pr)), facts['rounds']), 'round')}, {facts['lines']} lines",
        pr=pr,
        repo=repo,
        head=facts.get("head"),
        merged_branch=facts.get("branch"),
        merged_tree=t["worktree"],
        tree_identity=worktree_identity(t["worktree"]),
        attempt=t["reopens"],
        rounds=facts["rounds"],
        lines=facts["lines"],
        followup_of=parent,
        for_seat=t["owner"],
        model=t["model"],
    )


def cmd_outcome(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    chief(seat, "records an outcome")
    repo = repo_of(args)
    tickets = fold(read_events(run)[0])
    t = put_back(ticket(tickets, args.id), "its outcome is recorded")
    pr = args.pr if args.pr is not None else t["pr"]
    if pr is None:
        raise BoardError(f"{t['id']} has no PR on the board: pass --pr N")
    use_repo = repo or t.get("repo")
    if not use_repo and not in_repo(t, os.environ.get("GH_REPO")):  # gh reads it before the worktree
        raise BoardError(f"GH_REPO is not the repo of {t['id']}: pass --repo OWNER/NAME")
    parent = on_board(args.followup_of or t["followup_of"], tickets)
    if parent == t["id"]:
        raise BoardError(f"{t['id']} cannot follow itself up")
    attempt = (t["pr"], t["owner"], t["taken_at"])
    facts = pr_facts(int(pr), workdir(t), use_repo)  # outside the lock: GitHub may be slow
    if not facts["merged"]:
        raise Refused(f"PR {pr} is not merged; record its outcome once it merges")

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = put_back(ticket(tickets, args.id), "its outcome is recorded")
        if (t["pr"], t["owner"], t["taken_at"]) != attempt:
            raise Refused(
                f"{t['id']} changed while PR {pr} was read (now PR {t['pr']}, "
                f"{t['owner']}); run outcome again"
            )
        return [outcome_event(seat, t, int(pr), facts, parent, use_repo)]

    change(run, build)
    got = fold(read_events(run)[0])[args.id]
    print(f"{args.id}: {got['grade']} ({got['reason']}), {facts['lines']} lines")
    remind_grade(seat, got)
    remind_cleanup(got)
    return 0


def cmd_regression(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    evidence = one_line(args.evidence, "evidence")

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        charged: dict[str, Any] = {}
        if not t["outcome"]:  # with no PR to charge, it is a deduction on the attempt of the seat that did the work
            if t["pr"] or t["state"] != "done" or not (who := t["owner"]):
                raise Refused(f"{t['id']} has no merged outcome; a regression is recorded against merged work, or finished work with no PR")
            charged = {"for_seat": who, "model": model_on(run, t, who), "code": "regression", "points": 2, "why": evidence}
        audit, chain = next_id(tickets), chain_of(t["id"], tickets)
        built = f" ({', '.join(chain)})" if chain else ""
        title = f"Audit {t['id']} and everything built on it{built}: {evidence}"[:200]
        return [
            event(
                seat, "regression", t["id"], text=f"regression: {evidence}", audit=audit, **charged
            ),
            event(seat, "add", audit, title=title, prio=0, **{"class": "hard"}),
        ]

    audit = change(run, build)[1]
    print(f"{args.id}: regression recorded; {audit['id']} audits it: {audit['title']}")
    return 0


def cmd_backfill(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    chief(seat, "backfills outcomes")
    repo = repo_of(args)
    found: dict[str, dict[str, Any]] = {}
    skipped: list[str] = []
    for t in fold(read_events(run)[0]).values():
        if t["state"] not in ("review", "done") or not t["owner"] or merged_pr(t):
            continue
        if t["pr"] is None:
            skipped.append(f"{t['id']} (no PR)")
            continue
        use_repo = repo or t.get("repo")
        if not in_repo(t, use_repo or os.environ.get("GH_REPO")):
            skipped.append(f"{t['id']} (PR {t['pr']} is in another repo)")
            continue
        try:
            facts = pr_facts(int(t["pr"]), workdir(t), use_repo)
        except BoardError as e:
            skipped.append(f"{t['id']} (PR {t['pr']}: {e})")
            continue
        if facts["merged"]:
            found[t["id"]] = (int(t["pr"]), (t["owner"], t["taken_at"]), facts, use_repo)
        else:
            skipped.append(f"{t['id']} (PR {t['pr']} not merged)")

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for tid, (pr, attempt, facts, use_repo) in found.items():
            t = tickets[tid]
            if merged_pr(t) or t["state"] not in ("review", "done"):
                continue
            if t["pr"] is None or int(t["pr"]) != pr:
                skipped.append(f"{tid} (PR changed to {t['pr']} during the read)")
                continue
            if (t["owner"], t["taken_at"]) != attempt:
                skipped.append(f"{tid} (retaken by {t['owner']} during the read)")
                continue
            out.append(outcome_event(seat, t, pr, facts, t["followup_of"], use_repo))
        return out

    new = change(run, build) if found else []
    rest = f"; skipped: {', '.join(skipped)}" if skipped else ""
    print(f"recorded {plural(len(new), 'outcome')}{rest}")
    if new:
        current = tickets_now(run)
        for e in new:
            remind_cleanup(current[e["id"]])
    return 0


def cmd_grade(run: Path, args: argparse.Namespace) -> int:
    seat = seat_of(args, run)
    text = one_line(args.note, "note", sys.maxsize)
    if text.upper() in GRADES:
        raise BoardError(
            'say what happened, with a letter for each part of the work: --part "<part>: <letter>, <why>"'
        )
    if args.deduct or args.give_back is not None:
        return deduct(run, seat, args, text)
    words: dict[str, Any] = {k: one_line(getattr(args, k), k, sys.maxsize) for k in GRADE_WORDS if getattr(args, k)}
    if args.part:
        words["parts"] = [lettered(p, "--part") for p in args.part]
    if args.plan:
        words["plan"] = lettered(args.plan, "--plan") | {"work": PLANNING}
    if args.for_seat and not words:
        raise BoardError("--for goes with --deduct, --give-back or a grade (--part, --work, --strengths ...)")
    said = {"text": brief(text), "what_happened": text} if words else {"text": kept(run, text, "note", args.id)}

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        chief(seat, "grades")
        t = put_back(ticket(tickets, args.id), "note its grade", BLOCKED)
        who = args.for_seat or t["owner"]
        return [event(seat, "grade", t["id"], for_seat=who, model=model_on(run, t, who), **said, **words)]

    (e,) = change(run, build)
    print(f"{args.id}: graded; {standing(run, args.id, e['for_seat'])}" if words else f"{args.id}: noted ({said['text']})")
    types = {t["work"] for t in types_of(store.store_for(run).master())}
    known = types | {type_name(g.get("work")) for g in read_events(run)[0] if g.get("means")}
    if types and "work" in words and type_name(words["work"]) not in known:
        print(f'new type of work "{type_name(words["work"])}": use one from `board work`, or grade it again with '
              '--means "<what it covers>"')
    return 0


def lettered(text: str, flag: str) -> dict[str, Any]:
    """`text`, "<letter>, <why>" and for a part its name before them, as what the grade keeps of it."""
    name = r"(?P<part>[^\s:].*?)\s*:\s*" if flag == "--part" else ""
    got = re.fullmatch(name + r"(?P<grade>[A-DF])(?:\s*[,;:]|\s+[-–—])\s+(?P<why>\S.*)", one_line(text, flag, sys.maxsize), re.IGNORECASE)
    if not got:
        raise BoardError(f'{flag} {text!r}: write "{"<part>: " if name else ""}<letter>, <why>", the letter A, B, C, D or F')
    said = got.groupdict()
    return said | {"grade": said["grade"].upper(), "points": GRADES[said["grade"].upper()]}


def type_name(work: Any) -> str:
    """A type of work as every lane writes it, whatever its capitals and spaces (work_type in sync/setup.sql does the same)."""
    return " ".join(str(work or "").lower().split())


def types_of(every: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The types of work in every lane's grades, the most graded first, each with its models, the best first."""
    out: dict[str, dict[str, Any]] = {}
    for m in every:
        for w in m.get("work") or []:
            kind = out.setdefault(w["work"], {"work": w["work"], "means": w["means"], "pieces": 0, "models": []})
            kind["pieces"] += w["pieces"]
            kind["models"].append((m["model"], w["average"], w["pieces"]))
    for kind in out.values():
        kind["models"].sort(key=lambda m: (-m[1], -m[2], m[0]))
    return sorted(out.values(), key=lambda k: (-k["pieces"], k["work"]))


def brief(text: str) -> str:
    """`text` for a board row; the event keeps the whole of it in a field of its own."""
    text = secrets_hidden.hide(text)
    return text if len(text) <= LONG else f"{text[:HEAD]} …"


def model_on(run: Path, t: dict[str, Any], seat: str) -> str | None:
    """The model of `seat`'s attempt at `t`: the seat may have been restarted on another since."""
    return t["models"][seat] if seat in t["models"] else roster(run).get(seat, {}).get("model")


def standing(run: Path, tid: str, seat: str) -> str:
    """What `seat` has on `tid` now: "agent2 has a C (2 points)"."""
    events = read_events(run)[0]
    g = [g for g in graded(events, fold(events), tid, roster(run)) if g["agent"] == seat][-1]
    if not g["grade"]:
        return f'{seat} has no grade yet: give each part of the work a letter with --part "<part>: <letter>, <why>"'
    return f"{seat} has a{'n' if g['grade'] in 'AF' else ''} {g['grade']} ({g['points']:g} points)"


def deduct(run: Path, seat: str, args: argparse.Namespace, text: str) -> int:
    """`grade ID --deduct CODE EVENT`: a judged deduction from the rubric, charged to the seat that
    holds or last held the ticket (or --for, such as the orchestrator) and the model it ran. --deduct POINTS
    is one no code names, and --give-back POINTS a deduction of less than nothing."""
    code, off = args.deduct, DEDUCTIONS.get(args.deduct)
    if code not in DEDUCTIONS:
        try:
            off = float(code or args.give_back)
        except ValueError:
            raise BoardError(f"{code!r} is not a deduction: a number of points, or one of: {', '.join(DEDUCTIONS)}")
        if not 0 < off <= GRADES["A"]:
            raise BoardError(f"{off:g} points: a grade runs from 0 to {GRADES['A']}")
        code, off = ("other", off) if code else ("given-back", -off)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        chief(seat, "changes a grade's points")
        t = ticket(tickets, args.id)
        who = args.for_seat or t["owner"]
        if not who:
            raise Refused(f"nobody has held {t['id']}: name the seat with --for")
        return [
            event(
                seat,
                "deduct",
                t["id"],
                text=f"{code}: {brief(text)}",
                why=text,
                code=code,
                points=off,
                auto_f=off is None,
                for_seat=who,
                model=model_on(run, t, who),
            )
        ]

    (e,) = change(run, build)
    print(f"{args.id}: {code} ({brief(text)}); {standing(run, args.id, e['for_seat'])}")
    return 0


def defect_classes(run: Path, tid: str) -> list[str]:
    """The defect classes recorded in this run, and on `tid` in any run, in order of first use: a
    finding never changes the number of a class already listed."""
    mine = store.store_for(run).run_id
    found = [e for e in read_events(run)[0] if e["op"] == "finding" and e.get("defect")]
    return list(dict.fromkeys(str(e["defect"]) for e in found if e["id"] == tid or ours(e, mine)))


def findings_alert(t: dict[str, Any]) -> str | None:
    if t["stop"] or len(t["findings"]) < FINDINGS_ALERT:
        return None
    classes = len(set(t["findings"]))
    return (
        f"{t['id']} has {len(t['findings'])} findings across {classes} "
        f"{'class' if classes == 1 else 'classes'} since the last redesign — "
        "check whether two share one cause; if none do, carry on"
    )


def cmd_finding(run: Path, args: argparse.Namespace) -> int:
    """A valid review finding on a ticket, with the defect class the model named for it. The
    FINDINGS_STOP-th of one class stops the patching until a redesign ruling, not the record. The model picks a
    class from the list by number, or says why a new one differs, so one cause keeps one name."""
    t = ticket(tickets_now(run), args.id)
    known = defect_classes(run, args.id)
    if args.defect is None:
        if t["findings"]:
            summary = ", ".join(
                f"{n}. {c} ({here})"
                for n, c in enumerate(known, 1)
                if (here := t["findings"].count(c))
            )
            print(f"on {t['id']} ({len(t['findings'])} active): {summary}")
        for n, c in enumerate(known, 1):
            here = t["findings"].count(c)
            print(f"{n}. {c}" + (f" ({here} on {t['id']})" if here else ""))
        if not known:
            print("no defect classes in this run yet")
        print(f'board finding {t["id"]} <number>, or "<class>" --new "<why it is different>"')
        return 0
    seat = seat_of(args, run)
    defect = one_line(args.defect, "defect class", 120)
    why = one_line(args.new, "why") if args.new else None
    if defect.isdigit():
        if not 1 <= int(defect) <= len(known):
            raise BoardError(f"there is no class {defect}: `finding {t['id']}` lists them")
        defect = known[int(defect) - 1]
    elif known and defect not in known and not why:
        lines = "".join(f"\n  {n}. {c}" for n, c in enumerate(known, 1))
        raise Refused(
            f"{defect!r} is a new class: pick one of these by number, or add it with "
            f'--new "<why it is different>":{lines}'
        )

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        who = t["seat"] or t["owner"]  # whose work it is; None on a ticket nobody has held
        model = t["models"].get(who)
        return [
            event(seat, "finding", t["id"], text=f"finding: {defect}", defect=defect, why=why,
                  pr=t["pr"], for_seat=who, model=model)
        ]  # fmt: skip

    change(run, build)
    t = tickets_now(run)[args.id]
    n = t["findings"].count(defect)
    print(f"{args.id}: {plural(n, 'finding')} of {defect!r} since the last redesign")
    if t["stop"]:
        print(f"stop: {stopped(t)}")
    elif msg := findings_alert(t):
        print(f"alert: {msg}")
    return 0


def cmd_round(run: Path, args: argparse.Namespace) -> int:
    """`round ID CAUSE TEXT`: a review round that just ended in another push, and why."""
    seat = seat_of(args, run)
    chief(seat, "records review rounds")
    text = kept(run, args.text, "round", args.id)  # a long one was refused 10 times in one run (2026-12-13)
    t = ticket(tickets_now(run), args.id)
    if t["pr"] is None:
        raise BoardError(f"{t['id']} has no PR on the board: `board.py note {t['id']} ... --pr N`")
    if not t["owner"]:
        raise Refused(f"nobody has held {t['id']}")
    pr, head, attempt = t["pr"], None, (t["pr"], t["owner"], t["taken_at"])
    try:
        head = pr_facts(int(pr), workdir(t), t.get("repo"))["head"]  # outside the lock: GitHub may be slow
    except BoardError as e:
        print(f"warning: recorded without PR {pr}'s head ({e})", file=sys.stderr)

    duplicate = False

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal duplicate
        t = ticket(tickets, args.id)
        if (t["pr"], t["owner"], t["taken_at"]) != attempt:
            raise Refused(
                f"{t['id']} changed while PR {pr} was read (now PR {t['pr']}, "
                f"{t['owner']}); run round again"
            )
        prior = recorded(t, pr)
        duplicate = bool(head and prior and prior[-1].get("head") == head and prior[-1].get("cause") == args.cause)
        return [
            event(seat, "round", t["id"], text=f"round, {args.cause}: {text}", cause=args.cause,
                  pr=pr, head=head, for_seat=t["owner"], model=t["model"])
        ]  # fmt: skip

    change(run, build)
    t = tickets_now(run)[args.id]
    rounds = recorded(t, pr)
    n = rounds_of(t, pr)
    print(f"{args.id}: PR {pr} is on round {n} ({causes(rounds)})")
    if duplicate:
        print(f"warning: PR {pr} ({args.id}) already recorded a {args.cause} round at {head[:10]}", file=sys.stderr)
    fixes = sum(r.get("cause") == "fix" for r in rounds)
    if args.cause == "fix" and fixes >= FIX_ROUNDS_ALERT:
        print(
            f"alert: PR {pr} ({args.id}) has {fixes} fix rounds — narrow the recurring surface "
            f"out into a follow-up ticket or park it (`board block {args.id} ...`) instead of another patch round"
        )
    return 0


def handoff_line(t: dict[str, Any]) -> str:
    h = t["handoff"]
    return f"{local(h['ts'])} {h['by']}: {h['text']}"


def cmd_handoff(run: Path, args: argparse.Namespace) -> int:
    """`handoff ID TEXT` records a ticket's handoff; `handoff ID` prints its last one; `handoff`
    alone prints the text for the project's issue; `handoff --seat SEAT` prints that seat's history in this run."""
    if args.id is None:
        who = args.of or (args.seat if args.seat not in chiefs() else None)
        print(seat_history(run, who) if who else pick_up_here(run))
        return 0
    if args.text is None:
        t = ticket(tickets_now(run), args.id)
        print(f"{args.id}: {handoff_line(t) if t['handoff'] else 'no handoff yet'}")
        return 0
    if args.of:
        args.seat = args.of
    seat = seat_of(args, run)
    text = kept(run, args.text, "handoff", args.id, FINDING_LIMIT)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        ticket(tickets, args.id)
        return [event(seat, "handoff", args.id, text=text)]

    change(run, build)
    print(f"{args.id}: handed off ({text})")
    unlisted_pr(run, args.id, args.text)
    return 0


def mistake_line(m: dict[str, Any]) -> str:
    return " ".join(
        f"- mistake {m['n']}, {m['for_seat']} ({m['kind']}): {m['what']}"
        f" {'It answered: ' + m['answer'] if m['answer'] else 'No answer.'}"
        f"{' Struck: ' + (m['struck'].partition('struck: ')[2] or m['struck']) if m.get('struck') else ''}".split()
    )


def seat_history(run: Path, seat: str) -> str:
    """What `seat` did, what was recorded about its work, and its numbered mistakes in this run."""
    events = read_events(run)[0]
    mine = store.store_for(run).run_id
    rows = [
        f"- {local(e['ts'])} {e['id']}: {e.get('text') or OP_TEXT[e['op']]}"
        for e in events
        if ours(e, mine) and seat in (e.get("by"), e.get("for_seat"), e.get("to"))
    ]
    own = [mistake_line(m) for m in mistakes(run, events, struck=True) if m["for_seat"] == seat]
    out = rows or [f"{seat} has no history in this run"]
    out += ["", "## Mistakes"] + (own or ["(none)"])
    return "\n".join(out)


def pick_up_here(run: Path) -> str:
    """The text of the run's "Pick up here" issue: every open ticket with its last handoff, what
    waits on the person, what went wrong, and the started tickets with no handoff."""
    events, _ = read_events(run)
    tickets = fold(events)
    mine = store.store_for(run).run_id
    open_ = sorted(
        (t for t in tickets.values() if t["state"] != "done"), key=lambda t: (t["prio"], t["order"])
    )
    started = [t for t in open_ if t["owner"] or t["state"] != "open"]
    out = [f"# Pick up here: {run.name}", "", "## Open"]
    for t in started:
        pr = f", PR {t['pr']}" if t["pr"] else ""
        out.append(f"- **{t['id']}** {t['title']}: {t['state']}, {t['seat'] or t['owner'] or 'nobody'}{pr}")
        if t["handoff"]:
            out.append(f"  - {handoff_line(t)}")
    out += [] if started else ["(none)"]
    later = [t for t in open_ if t not in started]
    out += ["", "## Not started"] + ([f"- **{t['id']}** {t['title']}" for t in later] or ["(none)"])
    asks = [f"- **{t['id']}** {t['last']['text']}" for t in open_ if t["state"] == "waiting"]
    asks += [f"- **{t['id']}** {t['ask']['text']}" for t in open_ if t["state"] == "taken" and t["ask"]]
    out += ["", f"## Needs {human.name()}"] + (asks or ["(none)"])
    wrong = [
        f"- {e['id']}: {e.get('text')}"
        for e in events
        if ours(e, mine)
        and (e["op"] in ("deduct", "regression") or (e["op"] == "reopen" and e.get("cause") == "defect"))
        and e.get("code") != "given-back"
    ]
    wrong += [f"- {e.get('for_seat')} was held: {e.get('text')}" for e in events if e["op"] == "hold" and ours(e, mine)]
    wrong += [mistake_line(m) for m in mistakes(run, events, struck=True)]
    out += ["", "## What went wrong"] + (wrong or ["(nothing recorded)"])
    out += ["", "## Not verified", "(the orchestrator's: what nobody has run)"]
    bare = [t["id"] for t in started if not t["handoff"]]
    out += ["", f"No handoff yet: {', '.join(bare)}" if bare else "Every started ticket has a handoff."]
    return "\n".join(out)


def pr_state(run: Path, t: dict[str, Any]) -> str | None:
    """GitHub's state of ticket `t`'s PR (OPEN, CLOSED or MERGED), or None when it cannot be read.
    The repo is the ticket's recorded `repo`, else its worktree's, else the run's home for a ticket
    that never named one; a named worktree that is gone with no recorded `repo` leaves the repo
    unknown, and with none known gh would read whatever repo the caller stands in, so both are unreadable."""
    repo = t.get("repo")
    if not repo and t["worktree"] and not workdir(t):
        return None
    home = str(roster_file(run).get("dir") or "")
    cwd = workdir(t) or (home if not repo and home and Path(home).is_dir() else None)
    if cwd is None and not (repo or os.environ.get("GH_REPO")):
        return None
    try:
        got = gh_graphql({"number": int(t["pr"])}, cwd, repo, PR_NOW)
    except (BoardError, ValueError):
        return None
    p = ((got.get("data") or {}).get("repository") or {}).get("pullRequest")
    return p.get("state") if p else None


PICK_UPS = ("add", "take", "reassign", "reopen")


def run_attempts(events: list[dict[str, Any]], run_id: str | None) -> tuple[set[str], set[str]]:
    """The ids of this run's tickets (their newest pick-up was in this run: an earlier run's are
    not this team's), and of those whose handoff covers the latest attempt (written after the
    ticket was last taken or reopened, by event order, as times are kept only to the second, and
    in this run: an earlier run's handoff describes that run's work)."""
    picked: dict[str, dict[str, Any]] = {}
    taken: dict[str, int] = {}
    handed: dict[str, int] = {}
    for i, e in enumerate(events):
        tid = str(e["id"])
        if e["op"] in PICK_UPS:
            picked[tid] = e
        if e["op"] in ("take", "reassign", "reopen"):
            taken[tid] = i
        elif e["op"] == "handoff" and ours(e, run_id):
            handed[tid] = i
    mine = {tid for tid, e in picked.items() if ours(e, run_id)}
    return mine, {tid for tid, i in handed.items() if i > taken.get(tid, -1)}


def unanswered(run: Path, tickets: dict[str, dict[str, Any]], events: list[dict[str, Any]]) -> list[str]:
    """Each of `tickets` that waits on the person, whose newest comment there is later than all the orchestrator has
    written on it that reaches them, as `T1 (12-31 05:42)`. A handoff is no answer: Slack never shows it. Events are
    stamped to the second, so one in the comment's own second counts as the answer. A file run has no comments."""
    st = store.store_for(run)
    waiting = [tid for tid, t in tickets.items() if t["state"] == "waiting"]
    if not st.pg or not waiting:
        return []

    def second(ts: str) -> datetime:
        return parse_ts(ts).replace(microsecond=0)

    said = st.comments()  # oldest first
    asked = {c["ticket"]: c["ts"] for c in said if c["by"] == human.seat()}
    wrote = [(c["ticket"], second(c["ts"])) for c in said if c["by"] == "orchestrator"]
    wrote += [(str(e["id"]), second(e["ts"])) for e in events if e.get("by") == "orchestrator" and e["op"] in wake.SLACK_OPS]
    return [
        f"{tid} ({local(asked[tid])})"
        for tid in waiting
        if tid in asked and not any(on == tid and at >= second(asked[tid]) for on, at in wrote)
    ]


def left_open(run: Path, events: list[dict[str, Any]]) -> list[str]:
    """What stops the team from ending, one line each: on the whole board, a reply from the person that nobody
    answered (`unanswered`), as a question carried from an earlier run is answered in this one; and among this
    run's tickets, a done ticket whose PR GitHub still shows open (or cannot show), a ticket still taken, and a
    started ticket that is neither done nor merged and has no handoff for its latest attempt. A PR still open is no reason
    by itself: the ticket's handoff carries it on. A ticket reopened after its merge is not merged work: only one in review with
    its PR merged is."""
    mine, handed = run_attempts(events, store.store_for(run).run_id)
    board = fold(events)
    tickets = {tid: t for tid, t in board.items() if tid in mine}
    out = []
    for owed in unanswered(run, board, events):
        tid = owed.split(" (")[0]
        out.append(f"{owed}: {human.name()} replied and nobody answered: `board comment {tid} '<answer>'` "
                   f"or `board done {tid} \"<their words>\"`")  # fmt: skip
    for t in sorted(tickets.values(), key=lambda t: t["order"]):
        if t["state"] == "done":
            # only a PR closed unmerged needs no outcome; a merged one is graded by `board outcome`, when a seat
            # put the ticket back (one no seat took has no grade, and its handoff says so)
            if t["pr"] and not merged_pr(t) and (state := pr_state(run, t)) != "CLOSED" and (t["owner"] or state != "MERGED"):
                why = {
                    "OPEN": "is still open though the ticket is done: close it or merge it",
                    "MERGED": f"merged with no outcome recorded: `board outcome {t['id']}`",
                }.get(str(state), "could not be read from GitHub though the ticket is done")
                out.append(f"PR {t['pr']} ({t['id']}) {why}")
            continue
        # A PR still open does not stop the end: its ticket's handoff (asked for below) carries it on.
        if t["pr"] and t["owner"] and not merged_pr(t) and pr_state(run, t) == "MERGED":
            out.append(f"PR {t['pr']} ({t['id']}) merged with no outcome recorded: `board outcome {t['id']}`")
        if t["state"] == "taken":
            out.append(f"{t['id']} is taken by {t['seat']}: put it back, drop it or block it")
        merged = t["state"] == "review" and merged_pr(t)
        if (t["owner"] or t["state"] != "open" or t["pr"]) and t["id"] not in handed and not merged:
            out.append(f"{t['id']} has no handoff: `board handoff {t['id']} '<state; what is left; next step>'`")
    return out


def ended_marker(run: Path) -> Path:
    """Written by `left --end` once nothing is left; while it exists, this run's board takes no
    change. It lives in the run folder: a team's runs share the board lock, not their end."""
    return run / "ended"


def clear_shutdown(run: Path) -> None:
    """Clear active manual-shutdown locks, held shutdown messages, and logbook state when a closed board is reopened."""
    locks = run / "locks"
    if locks.is_dir():
        for p in locks.glob("shutdown-*"):
            if p.is_dir():
                try:
                    shutil.rmtree(p)
                except FileNotFoundError:
                    pass
    when_idle = run / "when-idle"
    if when_idle.is_dir():
        for msg in when_idle.glob("*/*.json"):
            try:
                row = json.loads(msg.read_text())
            except (OSError, ValueError):
                continue
            if row.get("from") == "minder" and "shutdown-ready " in str(row.get("text") or ""):
                msg.unlink(missing_ok=True)
    store.store_for(run).clear_shutdowns()


def cmd_left(run: Path, args: argparse.Namespace) -> int:
    """`left`: what stops the team from ending, and exit 1 while anything does. A record it cannot
    read may hold a ticket in flight, so any unreadable record refuses too. With --end, the check
    holds the board lock and, when nothing is left, closes the board to changes in the same hold,
    so no seat can start work between the check and the lane's end. --resume opens it again, for
    when the lane could not be ended after all. Both are the orchestrator's or the person's, and
    --end refuses a board already closed, so a second `lane-done` stops before it closes anything
    and its reopen can only undo its own close."""
    if not run.is_dir() or not (run / "agents.json").exists() and not (run / "store.json").exists():
        raise BoardError(f"run folder {run} is missing or holds no run, so what is left is unknown")
    if args.end or args.resume:
        chief(seat_of(args, run), "end the board or open it again")
    if args.resume:
        with locked(run):
            ended_marker(run).unlink(missing_ok=True)
        clear_shutdown(run)
        wake.nudge(run, "minder")
        wake.nudge(run, "pr_queue")
        print("the board takes changes again")
        return 0

    def check() -> int:
        events, bad = read_events(run)
        if bad:
            raise BoardError(f"{plural(bad, 'board record')} could not be read, so what is left is unknown")
        left = left_open(run, events)
        print("\n".join(f"- {x}" for x in left) if left else "nothing left: the team can end")
        return 1 if left else 0

    if not args.end:
        return check()
    with locked(run):
        if ended_marker(run).exists():
            raise BoardError("the board is already closed (another `lane-done`?); `board left --resume` opens it")
        code = check()
        if code == 0:
            ended_marker(run).write_text(now() + "\n")
        return code


def cmd_ruling(run: Path, args: argparse.Namespace) -> int:
    """`ruling ID redesign TEXT`: the orchestrator's redesign ruling, which ends the stop."""
    seat = seat_of(args, run)
    text = kept(run, args.text, "ruling", args.id)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        chief(seat, "records rulings")
        t = ticket(tickets, args.id)
        return [event(seat, "ruling", t["id"], text=f"{args.kind}: {text}", kind=args.kind)]

    change(run, build)
    t = tickets_now(run)[args.id]
    print(f"{args.id}: {args.kind} ruling recorded; " + (f"stop: {stopped(t)}" if t["stop"] else "the findings count starts again"))
    if (n := len(t["redesigns"])) > 1:  # one PR had 11, each a new rule for the same part (2026-12-23)
        where = "this PR" if t["pr"] else "this ticket"
        print(f"redesign {n} on {where}: name the part the findings are in and take it out, or move it to its own ticket; "
              "another rule for the same part is not a redesign")  # fmt: skip
    return 0


def cmd_reassign(run: Path, args: argparse.Namespace) -> int:
    """`reassign ID SEAT WHY`: a chief moves an open, taken or in-review ticket to another seat, with
    its branch and PR. The seat that held it, or put it in review, scores an F for the attempt, as a
    drop taken over by another seat does, except for a verified pre-work rung correction.
    An open ticket gets the checks `take` makes: its `needs`
    done, its outside PRs merged (--outside-merged), and no PR that comes before it."""
    seat = seat_of(args, run)
    why = one_line(args.why, "why")
    agents = roster(run)
    if agents and args.to not in agents:
        raise BoardError(f"{args.to!r} is not a seat of this run")
    chief(seat, "reassigns tickets")
    now = tickets_now(run).get(args.id)
    if now and now["state"] == "open":
        before_take(run, args.to, now, hold=False)

    def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        t = ticket(tickets, args.id)
        what = "merged" if t["state"] == "review" and merged_pr(t) else t["state"]
        if what not in ("open", "taken", "review"):
            raise Refused(f"{t['id']} is {what}; reassign an open, taken or in-review ticket")
        if t["state"] == "review" and t["owner"] == args.to:
            raise Refused(f"{t['id']} is {args.to}'s, in review: it fixes findings without a reassign")
        if t["seat"] == args.to:
            raise Refused(f"{args.to} already holds {t['id']}")
        if t["stop"]:
            raise Refused(stopped(t))
        if t["state"] == "open":  # starting it, so the checks `take` makes
            can_start(t, tickets)
            if t["waits_on"] and not args.outside_merged:
                raise Refused(
                    f"{t['id']} needs outside PR {', '.join(t['waits_on'])}: check it merged "
                    f"(gh pr view), then reassign with --outside-merged"
                )
        held = [x["id"] for x in tickets.values() if x["state"] == "taken" and x["seat"] == args.to]
        if held:
            raise Refused(f"{args.to} holds {held[0]}: it puts that back first")
        why_not = above(run, args.to, t)
        if why_not:
            raise Refused(why_not)
        model, effort = (agents.get(args.to, {}).get(k) for k in ("model", "reasoning"))
        correction = t.get("correction")
        if not (correction and t["state"] == "taken" and correction["holder"] == t["seat"]
                and correction["taken_at"] == t["taken_at"] and correction["to"] == t["class"]
                and above(run, t["seat"], t) and seat_rung(run, args.to)):
            correction = None
        return [event(seat, "reassign", t["id"], text=f"to {args.to}: {why}", to=args.to, model=model,
                      effort=effort, correction=correction)]

    change(run, build)
    print(f"{args.id}: reassigned to {args.to}")
    own = [e for e in read_events(run)[0] if str(e["id"]) == args.id]
    before = sum(e["op"] in ("take", "reassign") for e in own) - 1  # the attempt that the move ended
    for had, card in tally(own, {args.id: fold(own)[args.id]})[0].items():
        if any(i["attempt"] == before and i["reason"].endswith(f"reassigned to {args.to}") for i in card["items"]):
            print(f"{had} has an F for its attempt. If the move was not its doing: "
                  f'board grade {args.id} "<why>" --for {had} --give-back {GRADES["A"]}')
    return 0


def _diff_lines(wt: str, base: str) -> int | None:
    """Changed lines outside tests and lockfiles in `wt` against the merge base with `base`, or
    None when git cannot diff it."""
    out = git(wt, "diff", "--numstat", "--merge-base", base)
    if out is None:
        return None
    lines = 0
    for row in out.splitlines():
        added, deleted, path = (row.split("\t", 2) + ["", ""])[:3]
        if added.isdigit() and deleted.isdigit() and sized(path):
            lines += int(added) + int(deleted)
    return lines


def _cwd_linked_worktree() -> str | None:
    """The linked git worktree holding cwd (`.git` is a file, never a main checkout), else None."""
    try:
        top = git(os.getcwd(), "rev-parse", "--show-toplevel")
    except OSError:
        return None
    return top if top and (Path(top) / ".git").is_file() else None


def cmd_size(run: Path, args: argparse.Namespace) -> int:
    """A ticket's changed lines outside tests and lockfiles, from its worktree against the merge
    base with --base (or --lines, a planned count at Stop 1), checked against max_pr_lines."""
    limit = team_settings(run).get("max_pr_lines")
    tickets = tickets_now(run)
    t = ticket(tickets, args.id)
    recorded = workdir(t)
    wt = recorded or _cwd_linked_worktree()
    if args.lines is not None:
        lines, what = args.lines, "planned"
        # only the ticket's own worktree: a seat planning its next ticket may still sit in the last one's
        base = (args.base or default_base(recorded)) if recorded else None
        actual = _diff_lines(recorded, base) if recorded and base else 0
        if actual is None:
            print(secrets_hidden.hide(f"warning: git could not diff {recorded} against {base}; checked --lines only"), file=sys.stderr)
        elif actual > args.lines:
            print(f"warning: {t['id']} already has more changes; measured them in place of --lines {args.lines}", file=sys.stderr)
            lines, what = actual, "changed"
    else:
        if not wt:
            raise BoardError(
                secrets_hidden.hide(
                    f"{t['id']} has no worktree on this machine; register it with "
                    f'`board note {t["id"]} "<line>" --worktree <path>`, or pass --lines N only for a Stop 1 plan'
                )
            )
        base = args.base or default_base(wt)
        lines = _diff_lines(wt, base)
        if lines is None:
            raise BoardError(secrets_hidden.hide(f"git could not diff {wt} against {base}"))
        if not recorded:
            print(
                secrets_hidden.hide(
                    f"warning: {t['id']} has no recorded worktree; measured {wt}. "
                    f'Register it with `board note {t["id"]} "<line>" --worktree {shlex.quote(wt)}`'
                ),
                file=sys.stderr,
            )
        what = "changed"
    line = secrets_hidden.hide(f"{t['id']}: {lines} {what} lines outside tests and lockfiles")
    if not isinstance(limit, int):
        print(f"{line}; team.toml sets no max_pr_lines")
        return 0
    if lines > limit:
        raise Refused(f"{line}, over max_pr_lines {limit}: split the spec before building on")
    print(f"{line}; max_pr_lines {limit}")
    return 0


def suites_part(fields: str = "") -> str:
    """A commit's check suites: one per workflow run of an app, one in all for an app with no
    workflows; `fields` adds to each suite."""
    return (
        " checkSuites(first: 100, after: $suites) { nodes { conclusion updatedAt app { slug }"
        " matchingPullRequests(first: 100) { nodes { number } }"
        " workflowRun { workflow { databaseId } }" + fields + " } pageInfo { hasNextPage endCursor } }"
    )


SUITES = suites_part()
# a suite's check runs: the state each run reports itself (an app with no run has a suite, no runs)
RUNS = " checkRuns(first: 100) { nodes { name status conclusion title startedAt } pageInfo { hasNextPage } }"
SUITES_QUERY = (  # one line: gh passes it as a field
    "query($owner: String!, $name: String!, $oid: GitObjectID!, $suites: String) {"
    " repository(owner: $owner, name: $name) { object(oid: $oid) { ... on Commit {"
    + SUITES
    + " } } } }"
)
READY_QUERY = (  # one line: gh passes it as a field
    "query($owner: String!, $name: String!, $number: Int!, $threads: String, $reviews: String,"
    " $comments: String, $suites: String) {"
    " repository(owner: $owner, name: $name) { nameWithOwner"
    " defaultBranchRef { name target { ... on Commit { oid statusCheckRollup { state"
    " contexts(first: 100) { pageInfo { hasNextPage } nodes {"
    " ... on CheckRun { status conclusion isRequired(pullRequestNumber: $number) }"
    " ... on StatusContext { state isRequired(pullRequestNumber: $number) } } } } } } }"
    " pullRequest(number: $number) { number state headRefOid baseRefName mergeable mergeStateStatus reviewDecision"
    " commits(last: 1) { nodes { commit { oid statusCheckRollup { state }"
    + suites_part(RUNS)
    + " } } }"
    " reviews(first: 100, after: $reviews) { nodes { author { login __typename } commit { oid } body url submittedAt }"
    " pageInfo { hasNextPage endCursor } }"
    " comments(first: 100, after: $comments) { nodes { author { login __typename } body createdAt }"
    " pageInfo { hasNextPage endCursor } }"
    " reviewThreads(first: 100, after: $threads) { nodes { id isResolved }"
    " pageInfo { hasNextPage endCursor } } } } }"
)
# the machine-readable state a review bot keeps in its summary comment:
# {"<review>": {"commit_sha": ..., "status": "completed" | "running" | ...}, ...}
REVIEW_STATE = "codex-review-state:v1"


def ready_page(variables: dict[str, Any], cwd: str | None, repo: str | None) -> dict[str, Any]:
    """One `gh api graphql` read of READY_QUERY."""
    return gh_graphql(variables, cwd, repo, query=READY_QUERY)


def suites_page(variables: dict[str, Any], cwd: str | None, repo: str | None) -> dict[str, Any]:
    """One `gh api graphql` read of SUITES_QUERY."""
    return gh_graphql(variables, cwd, repo, query=SUITES_QUERY)


def commit_suites(oid: str, cwd: str | None, repo: str | None) -> list[dict[str, Any]]:
    """Every check suite of commit `oid`, read to the last page; none when GitHub cannot read it."""
    suites: list[dict[str, Any]] = []
    cursor: dict[str, str] = {}
    while True:
        got = suites_page({"oid": oid, **cursor}, cwd, repo)
        commit = ((got.get("data") or {}).get("repository") or {}).get("object") or {}
        found = commit.get("checkSuites") or {}
        suites += found.get("nodes") or []
        info = found.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return suites
        cursor = {"suites": info["endCursor"]}


def review_state(body: str) -> dict[str, Any] | None:
    """The review state a bot's summary comment carries, None when it carries none."""
    at = body.find(REVIEW_STATE)
    if at < 0:
        return None
    try:
        got, _ = json.JSONDecoder().raw_decode(body[at + len(REVIEW_STATE) :].lstrip())
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def of_pr(suites: list[dict[str, Any]], number: int) -> list[dict[str, Any]]:
    """The check suites GitHub matches to PR `number`: a commit's suites are shared by every PR
    whose branch ends there, and a run for another PR is no evidence about this one."""

    def matched(s: dict[str, Any]) -> list[Any]:
        return [m.get("number") for m in (s.get("matchingPullRequests") or {}).get("nodes") or []]

    return [s for s in suites if s and number in matched(s)]  # GitHub can return a null suite (2026-12-22)


def app_suites(suites: list[dict[str, Any]], bot: str) -> list[dict[str, Any]]:
    """The check suites of the app a bot posts as: a bot's login is its app's slug."""
    return [s for s in suites if s and (s.get("app") or {}).get("slug") == bot]


def workflow_ids(suites: list[dict[str, Any]], keep: Callable[[str | None], bool]) -> set[Any]:
    """The workflows, by id, with a suite whose conclusion `keep` accepts; an app with no
    workflows has one, None."""
    return {
        ((s.get("workflowRun") or {}).get("workflow") or {}).get("databaseId")
        for s in suites
        if keep(s.get("conclusion"))
    }


def passed(suites: list[dict[str, Any]]) -> set[Any]:
    """The workflows whose suite ended SUCCESS."""
    return workflow_ids(suites, lambda c: c == "SUCCESS")


def ran(suites: list[dict[str, Any]]) -> set[Any]:
    """The workflows that ran at all: a suite that ended any way but SKIPPED."""
    return workflow_ids(suites, lambda c: c != "SKIPPED")


def clean_pass(
    bot: str,
    then: str | None,
    head: list[dict[str, Any]],
    suites_at: Callable[[str], list[dict[str, Any]]],
) -> str | None:
    """Why a bot with no review on the head has still not reviewed it, None when its runs say it
    has: a bot that finds nothing leaves no review, only runs. A check suite belongs to one commit,
    so the head's own suites are runs on the head. Every suite of the bot's app there succeeded or
    was skipped (a run still going has no conclusion yet), and every workflow of that app that ran
    on `then`, the commit the bot last reviewed, succeeded here too: its review workflow may have
    failed there, and must not be allowed to go missing. Nothing readable on `then` is no pass."""
    mine = app_suites(head, bot)
    if not mine:
        return "no run of it at the head"
    if any(s.get("conclusion") not in ("SUCCESS", "SKIPPED") for s in mine):
        return "a run of it at the head is unfinished or failed"
    if not then:
        return "its last review names no commit"
    before = ran(app_suites(suites_at(then), bot))
    if not before:
        return f"no run of it on {then[:8]}, the commit it last reviewed"
    if not before <= passed(mine):
        return f"a workflow that ran on {then[:8]} did not pass at the head"
    return None


def head_suites(pr: dict[str, Any]) -> list[dict[str, Any]]:
    """The head commit's suites matched to this PR."""
    return of_pr((pr.get("checkSuites") or {}).get("nodes") or [], pr["number"])


def runs_of(suites: list[dict[str, Any]]) -> tuple[list[tuple[str, dict[str, Any]]], set[str]]:
    """Every check run of `suites` with its app's slug, and the apps whose run list is incomplete
    (more runs in one suite than one read returns). A run GitHub lists as null is {}: not read."""
    runs: list[tuple[str, dict[str, Any]]] = []
    cut: set[str] = set()
    for s in suites:
        app = (s.get("app") or {}).get("slug") or ""
        found = s.get("checkRuns") or {}
        runs += [(app, r or {}) for r in found.get("nodes") or []]  # GitHub can return a null run (2026-12-24)
        if (found.get("pageInfo") or {}).get("hasNextPage"):
            cut.add(app)
    return runs, cut


def newest_line(pr: dict[str, Any], bot: str) -> str:
    """The first line of `bot`'s newest comment on the PR, without HTML comments and alert markers."""
    for c in reversed((pr.get("comments") or {}).get("nodes") or []):
        if (c.get("author") or {}).get("login") == bot:
            body = re.sub(r"<!--.*?-->", "", str(c.get("body") or ""), flags=re.S)
            for line in body.splitlines():
                line = line.lstrip("> #*").strip()
                if line and not line.startswith("[!"):
                    return line
    return "no comment"


NO_REVIEWER = "no review bot has reported on it"
UNLISTED = "GitHub has not finished listing the checks"


def pending_bot(reason: str) -> str | None:
    """The login leading a pending reason, unless the reason names no bot."""
    return None if reason in (NO_REVIEWER, UNLISTED) else reason.partition(" ")[0]


def unreviewed(
    pr: dict[str, Any], suites_at: Callable[[str], list[dict[str, Any]]]
) -> tuple[list[str], dict[str, str]]:
    """Why the PR's head is not reviewed yet, one reason per review bot, and the bots that did not
    review it ({bot: why}) without holding it up. The reviewers are the bots that left a review or
    a summary comment with a review state. A bot's summary state decides for it: it must list a
    review, and every review it lists must be completed at the head; one it says failed, with the rest completed
    or never started, did not review it. A bot with no summary state
    needs a review on the head commit, or a clean pass of its runs there (`clean_pass`, which reads
    the suites of the commit it last reviewed through `suites_at`). If its check runs there all ended,
    with one failed or none passed (out of quota or paused, most often), it did not finish a review—even
    when it left a review such as a thread reply on the head—which waiting cannot change, and its runs'
    own titles say why: that never holds the PR up, whether or not another bot reviewed the head. A run list cut off by the read's
    page size cannot show that every run ended, so it is never taken as a decline. A check run still
    queued or going at the head is a reason whoever owns it, a reviewer that has posted or not.
    No reviewer at all is a reason too: an empty thread list is not a finished review. A run GitHub
    lists as null has no state: it is a reason (UNLISTED), and its bot is not taken to have declined."""
    head = pr["headRefOid"]
    number = pr["number"]
    suites = head_suites(pr)
    runs, cut = runs_of(suites)
    going = [
        (app, f"{app} {r['name']} is {str(r.get('status')).lower()}" if app and r else UNLISTED)
        for app, r in runs
        if r.get("status") != "COMPLETED"
    ]
    declined: dict[str, str] = {}

    def earlier(oid: str) -> list[dict[str, Any]]:
        return of_pr(suites_at(oid), number)

    bots: set[str] = set()
    at_head: set[str] = set()
    last: dict[str, str | None] = {}  # bot -> the commit of its last review
    states: dict[str, dict[str, Any]] = {}
    terminal_notice = f"<!-- coderabbit-review-terminal-notice:v1:{head} -->"
    terminal_failure = "<!-- This is an auto-generated comment: failure by coderabbit.ai -->"
    terminal_failed: dict[str, str] = {}  # bot -> createdAt of active terminal failure notice for head
    head_reviews: dict[str, list[str]] = {}  # bot -> submittedAt of reviews on head
    for r in (pr.get("reviews") or {}).get("nodes") or []:
        a = r.get("author") or {}
        if a.get("__typename") == "Bot":
            login = a["login"]
            bots.add(login)
            last[login] = (r.get("commit") or {}).get("oid")
            if last[login] == head:
                at_head.add(login)
                head_reviews.setdefault(login, []).append(str(r.get("submittedAt") or ""))
    for c in (pr.get("comments") or {}).get("nodes") or []:
        a = c.get("author") or {}
        if a.get("__typename") != "Bot":
            continue
        login, body = a["login"], str(c.get("body") or "")
        state = review_state(body)
        if state is not None:
            bots.add(login)
            states[login] = state
        if terminal_notice in body and terminal_failure in body:
            bots.add(login)
            terminal_failed[login] = str(c.get("createdAt") or "")
        elif login in terminal_failed:
            created = str(c.get("createdAt") or "")
            if not (created and terminal_failed[login]) or created >= terminal_failed[login]:
                terminal_failed.pop(login, None)
    for login, failed_at in list(terminal_failed.items()):
        if any(not (sub and failed_at) or sub > failed_at for sub in head_reviews.get(login, ())):
            terminal_failed.pop(login, None)
    for s in suites:
        app = (s.get("app") or {}).get("slug") or ""
        failed_at = terminal_failed.get(app)
        if not failed_at:
            continue
        updated = str(s.get("updatedAt") or "")
        s_runs = (s.get("checkRuns") or {}).get("nodes") or []
        if any(
            r and r.get("status") != "COMPLETED" and (str(r.get("startedAt") or "") > failed_at or updated > failed_at)
            for r in s_runs
        ):
            terminal_failed.pop(app, None)
    why = [] if bots else [NO_REVIEWER]
    terminal_declined: set[str] = set()
    for bot in sorted(bots):
        mine = [r for app, r in runs if app == bot]
        if bot in states:
            reviews = {k: v for k, v in states[bot].items() if isinstance(v, dict)}
            open_ = [
                name
                for name, v in reviews.items()
                if v.get("status") != "completed" or v.get("commit_sha") != head
            ]
            # a review it says failed (out of quota, 2026-12-19), the rest done or never started, is no review to wait for
            failed = [n for n in open_ if reviews[n].get("status") == "failed" and reviews[n].get("commit_sha") in (head, None)]
            if failed and all(n in failed or reviews[n].get("status") is None for n in open_):
                declined[bot] = f"{', '.join(failed)} failed in its summary"
            elif open_ or not reviews:  # a state naming no review is no finished review
                why.append(f"{bot} has not finished its {', '.join(open_ or ['review'])} at the head")
        elif (
            bot in terminal_failed
            and bot not in cut
            and all(mine)
            and not any(r.get("status") == "COMPLETED" and r.get("conclusion") == "SUCCESS" for r in mine)
        ):
            declined[bot] = "review failed (terminal notice)"
            terminal_declined.add(bot)
        else:  # check completed head runs even when the bot left a review (e.g. a thread reply) at head
            done = [r.get("conclusion") for r in mine if r.get("status") == "COMPLETED"]
            ended = (
                bool(mine)
                and bot not in cut
                and len(done) == len(mine)
                and (any(c in FAILED for c in done) or all(c in ("NEUTRAL", "SKIPPED") for c in done))
            )
            if ended:
                declined[bot] = ", ".join(sorted({str(r.get("title") or r["name"]) for r in mine}))
            elif bot not in at_head and not any(app == bot for app, _ in going):  # a run still going is listed below
                gap = clean_pass(bot, last.get(bot), suites, earlier)
                if gap:
                    why.append(f"{bot} has not reviewed the head: {gap}")
    why += dict.fromkeys(line for app, line in going if app not in terminal_declined or line == UNLISTED)  # one line for runs that share a name
    return why, declined


def rollup(commit: dict[str, Any] | None) -> str:
    """A commit's combined check state, `none` when it has no checks."""
    return str(((commit or {}).get("statusCheckRollup") or {}).get("state") or "none")


def blocking(pr: dict[str, Any], commit: dict[str, Any] | None) -> str:
    """The state of PR `pr`'s head checks as they hold up its merge: `rollup`, except that a check its
    base branch does not require (a review, a security scan) never holds it up. GitHub's
    mergeStateStatus is UNSTABLE when only such checks fail or still run."""
    state = rollup(commit)
    return "SUCCESS" if state not in ("SUCCESS", "none") and pr.get("mergeStateStatus") == "UNSTABLE" else state


FAILED = ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE")


def required(commit: dict[str, Any] | None) -> str:
    """The combined state of the checks a branch requires, of a commit whose rollup was read with each
    check's isRequired: `rollup` when they were not all read."""
    got = ((commit or {}).get("statusCheckRollup") or {}).get("contexts")
    if not got or got["pageInfo"]["hasNextPage"] or None in got["nodes"]:  # a null check was not read
        return rollup(commit)
    states = [
        n.get("conclusion") or ("PENDING" if "status" in n else n.get("state"))
        for n in got["nodes"]
        if n.get("isRequired")
    ]
    if any(s in FAILED for s in states):
        return "FAILURE"
    if any(s in ("PENDING", "EXPECTED", None) for s in states):
        return "PENDING"
    return "SUCCESS" if states else "none"


def not_required(every: str, held: str) -> str:
    """What `board ready` adds after a check state `held` that leaves out checks not required, when
    every check together says `every`."""
    return f" (checks not required are {every.lower()}: not waited on)" if every != held else ""


def ticket_of_pr(
    tickets: dict[str, dict[str, Any]], pr: Any, repo: str | None
) -> dict[str, Any] | None:
    """The ticket of PR number `pr` in `repo`, first one whose worktree says it is in that repo."""
    mine = [t for t in tickets.values() if str(t["pr"]) == str(pr) and in_repo(t, repo)]
    if not repo and len({repos_of(t) for t in mine} - {frozenset()}) > 1:
        ids = ", ".join(t["id"] for t in mine)
        raise BoardError(f"PR {pr} is in more than one repo ({ids}): pass --repo OWNER/NAME")
    return min(mine, key=lambda t: not repos_of(t), default=None)


def watched_ticket(tickets: Iterable[dict[str, Any]], pr: Any, repo: str, home: str) -> dict[str, Any] | None:
    """The ticket on PR number `pr` of `repo` (OWNER/NAME), as hooks/pr_queue.py tells the orchestrator
    of it: one whose recorded `repo` or worktree remote matches `repo`, or, for a ticket that never had
    either, the run's folder `home` has. A ticket in another repo with that number is not it, nor one
    whose worktree is gone with no recorded `repo`."""
    want = repo.lower()
    same = (t for t in tickets if str(t["pr"]) == str(pr))
    return next((t for t in same if want in (repos_of(t) if (t.get("repo") or t["worktree"]) else remotes(home))), None)


POINTS = re.compile(r"[A-Z][\w-]*(?: [\w-]+){0,3} (?:comments|findings):")  # a line that heads a part of a review's text


class _AdditionalComments(HTMLParser):
    """Extract `<li>` items from HTML `<details>` blocks whose `<summary>` names `Additional comments`."""

    def __init__(self) -> None:
        super().__init__()
        self.details: list[bool] = []
        self.summary: list[str] | None = None
        self.li_depth = 0
        self.buf: list[str] = []
        self.items: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "details":
            self.details.append(False)
        elif tag == "summary" and self.details and self.summary is None:
            self.summary = []
        elif self.summary is not None:
            for k, v in attrs:
                if k in ("alt", "title", "aria-label") and v:
                    self.summary.append(v)
        if any(self.details):
            if tag == "li":
                if self.li_depth == 0:
                    self.buf = []
                self.li_depth += 1
            elif self.li_depth > 0 and tag in ("br", "p", "div", "pre", "tr", "td", "th"):
                self.buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "summary" and self.summary is not None:
            if "additional comments" in " ".join(self.summary).lower():
                self.details[-1] = True
            self.summary = None
        elif tag == "li" and self.li_depth > 0:
            self.li_depth -= 1
            if self.li_depth == 0:
                if item := " ".join("".join(self.buf).split()):
                    self.items.append(item)
                self.buf = []
        elif tag == "details" and self.details:
            self.summary = None
            was = self.details.pop()
            if was and not any(self.details) and self.li_depth > 0:
                if item := " ".join("".join(self.buf).split()):
                    self.items.append(item)
                self.buf, self.li_depth = [], 0
        elif self.li_depth > 0 and tag in ("p", "div", "pre", "tr", "td", "th"):
            self.buf.append(" ")

    def handle_data(self, data: str) -> None:
        if self.summary is not None:
            self.summary.append(data)
        if self.li_depth > 0:
            self.buf.append(data)


def review_points(pr: dict[str, Any], head: str | None = None) -> list[dict[str, Any]]:
    """What the review bots wrote only in the text of their reviews of `pr`, on any commit or on `head` alone:
    each headed part, with its bot, commit and link and the `count` of points in it. The bot heads them in the
    block it means for an agent or in an HTML `Additional comments` `<details>` block; the part `Inline comments:`
    is threads already."""
    out = []
    for r in (pr.get("reviews") or {}).get("nodes") or []:
        a, oid = r.get("author") or {}, str((r.get("commit") or {}).get("oid") or "")
        if a.get("__typename") != "Bot" or head not in (None, oid):
            continue
        body = str(r.get("body") or "")
        parts: list[list[str]] = []
        part: list[str] | None = None
        for line in body.splitlines():
            if POINTS.fullmatch(line.strip()):
                parts.append(part := [line.strip()])
            elif line.startswith("```"):
                part = None
            elif part is not None:
                part.append(line)
        if not any(p[0].lower() == "additional comments:" for p in parts):
            parser = _AdditionalComments()
            parser.feed(body)
            parser.close()
            if parser.items:
                parts.append(["Additional comments:", *(f"- {item}" for item in parser.items)])
        for text in ("\n".join(p).strip() for p in parts if p[0] != "Inline comments:"):
            text = secrets_hidden.hide(text)
            count = max(1, len(re.findall(r"^- ", text, re.M)))
            out.append({"bot": a["login"], "commit": oid, "url": secrets_hidden.hide(str(r.get("url"))), "text": text, "count": count})
    return out


def whole_pr(
    number: int, cwd: str | None, repo: str | None
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """READY_QUERY's repository, PR `number` in it, and the PR's last commit. The PR's threads, reviews,
    comments and check suites are read to the last page: a bot whose summary sits past comment 100
    still counts."""
    paged = {
        "reviewThreads": "threads",
        "reviews": "reviews",
        "comments": "comments",
        "checkSuites": "suites",
    }
    seen: dict[str, list[dict[str, Any]]] = {k: [] for k in paged}
    cursors: dict[str, str] = {}
    left = set(paged)
    seen_head = None
    while left:
        got = ready_page({"number": number, **cursors}, cwd, repo)
        r = (got.get("data") or {}).get("repository") or {}
        p = r.get("pullRequest")
        if not p:
            raise BoardError(f"GitHub has no PR {number} in that repo")
        if seen_head not in (None, p["headRefOid"]):  # the pages must all describe one head
            raise BoardError(f"PR {number}: the head moved while reading; run it again")
        seen_head = p["headRefOid"]
        nodes = p["commits"]["nodes"]
        tip = nodes[0]["commit"] if nodes else {}  # the suites hang off the PR's last commit
        if tip.get("oid") != p["headRefOid"]:  # its checks and suites say nothing of the head
            raise BoardError(f"PR {number}: its last commit is not the head; run it again")
        no_suites = {"nodes": [], "pageInfo": {"hasNextPage": False}}
        lists = p | {"checkSuites": tip.get("checkSuites") or no_suites}
        for k in sorted(left):  # a list already read to its end is not counted again
            seen[k] += lists[k]["nodes"]
            info = lists[k]["pageInfo"]
            if info["hasNextPage"]:
                cursors[paged[k]] = info["endCursor"]
            else:
                left.discard(k)
    p = p | {k: {"nodes": v} for k, v in seen.items()}
    return r, p, tip


def cmd_ready(run: Path, args: argparse.Namespace) -> int:
    """The facts a ready claim rests on, read from GitHub: the PR's head, its unresolved review
    threads, the points that only a review's text holds (`review_points`: printed, never a reason to
    refuse), whether every review bot finished at the head (`unreviewed`, from its reviews,
    comments and check runs), whether it conflicts with its base, its checks at the head, and the
    default branch's checks. Threads, reviews, comments and suites are read to their last page.
    `--without BOT` accepts a bot from reviews or comments, or an app with a check run on
    this PR's head, even after that run ends. Open threads and required checks still count. Exit 1 when
    any of them says it is not ready, or the PR's ticket is held by the defect-class stop or by an
    unfinished regression audit."""
    repo = repo_of(args)
    asked, tickets = repo or os.environ.get("GH_REPO"), tickets_now(run)
    t = ticket_of_pr(tickets, args.pr, asked)
    if t and t["stop"]:
        raise Refused(stopped(t))
    if t and t["held_by"]:
        raise Refused(
            f"{t['id']} is held by regression audit {t['held_by']}: its PR merges after that audit is done"
        )
    by = args.seat or os.environ.get("TEAM_SEAT") or "orchestrator"  # `board --seat S ready N`
    if t:
        must_have_run(run, by, t, args.pr)
    cwd = workdir(t) if t else None
    use_repo = repo or (t.get("repo") if t else None)
    if cwd is None and not (use_repo or os.environ.get("GH_REPO")):
        raise BoardError(f"PR {args.pr}: pass --repo OWNER/NAME or set GH_REPO")
    r, p, tip = whole_pr(args.pr, cwd, use_repo)
    unresolved = [n["id"] for n in p["reviewThreads"]["nodes"] if not n["isResolved"]]
    checks = blocking(p, tip)
    base = r.get("defaultBranchRef") or {}
    # isRequired answers for the PR's base, so it speaks for main only when the PR merges into main
    stacked = p.get("baseRefName") != base.get("name")
    main_state = (rollup if stacked else required)(base.get("target"))
    if args.without:
        bots = {
            a["login"]
            for k in ("reviews", "comments")
            for n in p[k]["nodes"]
            if (a := n.get("author") or {}).get("__typename") == "Bot"
        }
        # READY_QUERY reads GraphQL Bot.login (github-actions), not REST user.login (github-actions[bot]).
        runs, _ = runs_of(head_suites(p))
        bots.update(app for app, check in runs if app and check)
        unknown = sorted(set(args.without) - bots)
        if unknown:
            raise Refused(
                f"--without {', '.join(unknown)}: not a known bot on PR {args.pr}"
                f" (known bots: {', '.join(sorted(bots)) or 'none'})"
            )
    pending, declined = unreviewed(p, lambda oid: commit_suites(oid, cwd, use_repo))
    print(f"PR {args.pr} ({p['state'].lower()}), head {p['headRefOid']}")
    if args.without:
        pending = [w for w in pending if w != NO_REVIEWER and pending_bot(w) not in args.without]
    declined = {k: v for k, v in declined.items() if k not in args.without}
    base_ref = p.get("baseRefName") or "its base"
    merges = str(p.get("mergeable") or "UNKNOWN")
    named = f" ({', '.join(unresolved)})" if unresolved else ""
    print(secrets_hidden.hide(f"  unresolved review threads: {len(unresolved)}{named}"))
    if points := review_points(p):  # a report, not a gate: whether each is answered is not on GitHub to read
        at: dict[tuple[str, str, str], int] = {}  # one review's parts together
        for x in points:
            key = (x["bot"], x["commit"][:8], x["url"])
            at[key] = at.get(key, 0) + x["count"]
        where = "; ".join(f"{bot} at {oid}: {n}, {url}" for (bot, oid, url), n in at.items())
        print(secrets_hidden.hide(f"  review text with no thread: {plural(sum(at.values()), 'point')} ({where})"))
    summary = "no reviews pending (with exclusions)" if declined or args.without else "every review bot finished"
    print(secrets_hidden.hide(f"  reviews at the head: {'; '.join(pending) or summary}"))
    if declined:
        print(secrets_hidden.hide(f"  did not review: {'; '.join(f'{k}: {v}' for k, v in declined.items())}"))
    for bot in args.without:  # its open threads still count above
        print(secrets_hidden.hide(f"  not waited on: {bot}, {newest_line(p, bot)}"))
    print(f"  merges into {base_ref}: {merges.lower()}")
    approval = str(p.get("reviewDecision") or "none required").lower()
    print(f"  approval: {approval}")
    print(f"  checks at the head: {checks.lower()}{not_required(rollup(tip), checks)}")
    print(f"  {base.get('name') or 'default branch'}: {main_state.lower()}{not_required(rollup(base.get('target')), main_state)}")
    if t:
        print(f"  ticket {t['id']}: {plural(len(t['findings']), 'finding')} since the last redesign")
        if t["ran"]:
            print(f"  real run: {t['ran']['text']} ({t['ran']['by']}, {local(t['ran']['ts'])})")
    else:  # said out loud: with no ticket, none of the ticket's own checks ran
        same = [o for o in tickets.values() if str(o["pr"]) == str(args.pr)]
        others = [f"{o['id']} has that number in {', '.join(sorted(repos_of(o)))}" for o in same]
        print(secrets_hidden.hide("; ".join([f"  ticket: none on this board has PR {args.pr} in {asked}", *others])))
    nots = []
    if p["state"] != "OPEN":
        nots.append(f"the PR is {p['state'].lower()}")
    if unresolved:
        nots.append(f"{plural(len(unresolved), 'review thread')} open")
    nots.extend(pending)
    if p["state"] == "OPEN" and merges == "CONFLICTING":
        nots.append(f"conflicts with {base_ref}")
    elif p["state"] == "OPEN" and merges != "MERGEABLE":
        nots.append(f"GitHub has not worked out whether it conflicts with {base_ref} yet: run it again")
    if checks not in ("SUCCESS", "none"):
        nots.append(f"checks {checks.lower()}")
    if why := run_problem(t, p["headRefOid"], remote=True):
        nots.append(why)
    if main_state not in ("SUCCESS", "none"):
        nots.append(f"{base.get('name') or 'the default branch'} is {main_state.lower()}")
    here = str(r.get("nameWithOwner") or "").lower()  # the repo gh read: PR numbers repeat across repos
    passed = was_ready(read_events(run)[0], str(args.pr), p["headRefOid"], here)
    if nots:
        why = secrets_hidden.hide(f"PR {args.pr} is not ready: {'; '.join(nots)}")
        if passed:  # it passed at this head before: the merge it allowed is taken back
            e = event(by, "unready", NO_TICKET, pr=args.pr, head=p["headRefOid"], repo=here, text=why)
            change(run, lambda _: [e])
        raise Refused(why)
    if p.get("mergeStateStatus") == "BLOCKED":  # a report, not a gate: a seat cannot approve its own PR
        why = "the team's own account cannot approve it; the orchestrator-loop skill, \"Merging\", says what to do"
        print(f"GitHub still blocks this merge (approval: {approval}): {why if approval == 'review_required' else 'a branch rule the checks above do not show'}")
    print(f"PR {args.pr} is ready at {p['headRefOid']}")
    if not passed:
        e = event(by, "ready", NO_TICKET, pr=args.pr, head=p["headRefOid"], repo=here, text=f"PR {args.pr} passed ready")
        change(run, lambda _: [e])
    return 0


def was_ready(events: list[dict[str, Any]], pr: str, head: str | None, repo: str | None) -> bool:
    """Whether the last `board ready` for PR `pr` of `repo` (owner/name) at commit `head` passed: a
    later failed check at the same head (a thread opened since, say) takes it back, as does a stop or
    regression audit its ticket is held by now. One that named no repo passed for none."""
    t = ticket_of_pr(fold(events), pr, repo) if repo else None
    if t and (t["stop"] or t["held_by"]):  # what `board ready` refuses at once
        return False
    said = [
        e["op"]
        for e in events
        if e["op"] in ("ready", "unready") and str(e.get("pr")) == pr and e.get("head") == head
        and bool(repo) and str(e.get("repo") or "").lower() == str(repo).lower()
    ]  # fmt: skip
    return said[-1:] == ["ready"]


def tickets_now(run: Path) -> dict[str, dict[str, Any]]:
    return fold(read_events(run)[0])


# ----------------------------------------------------------------------------------------- cards


def ours(e: dict[str, Any], run_id: str | None) -> bool:
    """Whether event `e` was recorded in run `run_id`. A file run (None) holds only its own."""
    return run_id is None or e.get("run_id") == run_id


def orchestrator_started(run: Path, events: list[dict[str, Any]] | None = None) -> bool:
    """Whether anyone but the run's own scripts has written to this run: the orchestrator's first
    message (`started`, hooks/team_prompt.py), any seat's or the person's event, or on Postgres a
    comment. A carried board's earlier runs do not count. `events` are read when not given."""
    st = store.store_for(run)
    if events is None:
        events = read_events(run)[0]
    return any(ours(e, st.run_id) and e.get("by") not in team.HELPERS for e in events) or (
        st.pg and st.has_run_comment()
    )


def pr_lines(
    events: list[dict[str, Any]], tickets: dict[str, dict[str, Any]], run_id: str | None
) -> list[dict[str, Any]]:
    """One line per PR of each ticket, oldest ticket first: its review rounds, each recorded round's
    cause and who held it, and whether this run touched it."""
    touched: dict[tuple[str, str], bool] = {}  # (ticket, PR) -> recorded in this run
    for e in events:
        if e.get("pr") is not None and e["id"] in tickets:
            key = (str(e["id"]), str(e["pr"]))
            touched[key] = touched.get(key, False) or ours(e, run_id)
    out = []
    for (tid, pr), now_ in touched.items():
        t = tickets[tid]
        merged, rounds = t["merged_prs"].get(pr), recorded(t, pr)
        live = str(t["pr"]) == pr and t["state"] != "done"
        held: dict[str, list[dict[str, Any]]] = {}
        for r in rounds:
            held.setdefault(str(r.get("for_seat")), []).append(r)
        out.append(
            {
                "pr": pr,
                "id": tid,
                "seat": str((merged or {}).get("for_seat") or t["owner"] or "-"),
                "state": "merged" if merged else "open" if live else "closed",
                "rounds": rounds_of(t, pr),
                "held": {seat: causes(rs) for seat, rs in held.items()},
                "this_run": now_,
            }
        )
    return out


def tally(
    events: list[dict[str, Any]], tickets: dict[str, dict[str, Any]], run_id: str | None = None
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """What `cards` adds up, per seat and per model."""

    def blank() -> dict[str, Any]:
        return {
            "taken": 0,
            "put": 0,
            "dropped": 0,
            "blocked": 0,
            "done": 0,
            "minutes": {},  # (ticket, attempt) -> how long it took, from take to put
            "ran": {},  # (ticket, attempt) -> the run it last moved in, whatever a later run says of it
            "points": [],
            "rounds": [],
            "followups": 0,
            "regressions": 0,
            "items": [],
            "judged": {},  # (ticket, charged seat, its attempt) -> the grade and deduct events against this card
            "defects": {},  # defect class -> the tickets it was found on
            "models": set(),
            "last": "",
        }

    seats: dict[str, dict[str, Any]] = {}
    models: dict[str, dict[str, Any]] = {}

    def both(seat: str, model: str) -> tuple[dict[str, Any], dict[str, Any]]:
        return seats.setdefault(seat, blank()), models.setdefault(model, blank())

    def failed(attempt: tuple[str, str], tid: str, why: str, e: dict[str, Any]) -> None:
        said = str((drops.get(tid, e) if why.startswith("dropped") else e).get("text") or "").removeprefix(f"to {e.get('to')}: ")
        lost = [{"points": -GRADES["A"], "why": f"{why}: {said}" if said else why}]
        for card in both(*attempt):
            card["items"].append({"id": tid, "seat": attempt[0], "model": attempt[1], "pr": None, "points": 0, "grade": "F",
                                  "attempt": nth.get((tid, attempt[0]), 0), "reason": why, "deductions": lost, "now": ours(e, run_id)})  # fmt: skip

    drops: dict[str, dict[str, Any]] = {}  # ticket -> its last drop event
    takes: Counter[str] = Counter()  # ticket -> how often it was taken: each time is an attempt, numbered from 1
    nth: dict[tuple[str, str], int] = {}  # (ticket, seat) -> the seat's newest attempt at it
    won: dict[tuple[str, str], int] = {}  # (ticket, PR) -> the attempt that its outcome is of

    held: dict[str, tuple[str, str, str]] = {}  # ticket -> (seat, model, taken at)
    # ticket -> (seat, model), not taken again yet
    dropped: dict[str, tuple[str, str]] = {}
    put: dict[str, tuple[str, str]] = {}  # ticket -> (seat, model) of its last put
    merged: set[str] = set()  # tickets with an outcome since their last take
    # tickets whose outcome belongs to an attempt reopened after it: that attempt is its F
    voided: set[str] = set()
    last_pr: dict[str, str] = {}  # ticket -> the PR of its last outcome
    # ticket -> the merged PRs of attempts reopened for no defect: each keeps its grade
    kept: dict[str, list[str]] = {}
    for e in events:
        op, tid, by, ts = (
            e["op"],
            str(e["id"]),
            str(e.get("by") or ""),
            str(e.get("ts") or ""),
        )
        if by and by not in (human.seat(), *team.HELPERS):
            card = seats.setdefault(by, blank())
            card["last"] = max(card["last"], ts)
        if op == "take":
            model = str(e.get("model") or "?")
            if tid in dropped and dropped[tid][0] != by:
                failed(dropped[tid], tid, f"dropped, taken over by {by}", e)
            dropped.pop(tid, None)
            put.pop(tid, None)
            merged.discard(tid)
            held[tid] = (by, model, ts)
            takes[tid] += 1
            nth[tid, by] = takes[tid]
            for card in both(by, model):
                card["taken"] += 1
            seats[by]["models"].add(model)
            seats[by]["ran"][tid, takes[tid]] = e.get("run_id")
        elif op == "reassign":
            to, model = str(e.get("to")), str(e.get("model") or "?")
            if tid in held:
                seat, was, started = held.pop(tid)
                correction = e.get("correction") or {}
                if (correction.get("holder"), correction.get("taken_at")) != (seat, started):
                    for card in both(seat, was):
                        card["dropped"] += 1
                    failed((seat, was), tid, f"reassigned to {to}", e)
            elif tid in put and put[tid][0] != to:
                failed(put[tid], tid, f"reassigned to {to}", e)
            elif tid in dropped and dropped[tid][0] != to:
                failed(dropped[tid], tid, f"dropped, reassigned to {to}", e)
            dropped.pop(tid, None)
            put.pop(tid, None)
            merged.discard(tid)
            held[tid] = (to, model, ts)
            takes[tid] += 1
            nth[tid, to] = takes[tid]
            for card in both(to, model):
                card["taken"] += 1
            seats[to]["models"].add(model)
            seats[to]["ran"][tid, takes[tid]] = e.get("run_id")
        elif op == "deduct" or (op == "grade" and e.get("what_happened")) or (op == "regression" and e.get("for_seat")):
            for card in both(who := str(e.get("for_seat") or ""), str(e.get("model") or "?")):
                card["judged"].setdefault((tid, who, nth.get((tid, who), 0)), []).append(e)
                card["regressions"] += op == "regression"
        elif op == "finding" and e.get("for_seat"):
            for card in both(str(e["for_seat"]), str(e.get("model") or "?")):
                found = card["defects"].setdefault(str(e.get("defect")), [])
                found += [] if tid in found else [tid]
        elif op in ("put", "drop", "block") and tid in held and not e.get("keep"):  # a kept block: still taken
            drops[tid] = e
            seat, model, t0 = held.pop(tid)
            key = {"put": "put", "drop": "dropped", "block": "blocked"}[op]
            seats[seat]["ran"][tid, nth[tid, seat]] = e.get("run_id")
            a, b = parse_ts(t0), parse_ts(ts)
            for card in both(seat, model):
                card[key] += 1
                if op == "put" and a and b:
                    card["minutes"][tid, nth[tid, seat]] = (b - a).total_seconds() / 60
            if op in ("put", "drop"):
                (put if op == "put" else dropped)[tid] = (seat, model)
        elif op == "outcome":
            merged.add(tid)
            voided.discard(tid)
            last_pr[tid] = str(e.get("pr"))
            seat = str(e.get("for_seat") or "")
            won[tid, last_pr[tid]] = nth.get((tid, seat), 0)
            if seat in seats:
                seats[seat]["ran"][tid, won[tid, last_pr[tid]]] = e.get("run_id")
        elif op == "reopen" and tid in put:
            attempt = put.pop(tid)
            if e.get("cause", "defect") == "defect":
                failed(attempt, tid, "reopened after put", e)
                if tid in merged:
                    voided.add(tid)
            elif tid in merged:
                kept.setdefault(tid, []).append(last_pr[tid])
    for tid, attempt in dropped.items():
        failed(attempt, tid, "dropped", drops[tid])
    for t in tickets.values():
        latest = outcome_pr(t)
        counted = [pr for pr in dict.fromkeys(kept.get(t["id"], [])) if pr != latest]
        counted += [latest] if latest and t["id"] not in voided else []
        for pr in counted:
            o, got = t["merged_prs"][pr], t["marks"][pr]
            for card in both(str(o.get("for_seat") or ""), str(o.get("model") or "?")):
                card["rounds"].append(got["rounds"])
                card["followups"] += got["followups"]
                card["regressions"] += got["regressions"]
                card["items"].append(
                    {"id": t["id"], "seat": str(o.get("for_seat") or ""), "model": str(o.get("model") or "?"), "pr": o.get("pr"),
                     "attempt": won.get((t["id"], pr), 0), "points": got["points"], "grade": got["grade"], "reason": got["reason"],
                     "deductions": losses(t, pr), "now": ours(o, run_id), "review": got["review"], "broke": 2 * got["regressions"]}
                )  # fmt: skip
        if t["state"] == "done" and t["owner"]:
            seats.setdefault(t["owner"], blank())["done"] += 1
            models.setdefault(str(t["model"] or "?"), blank())["done"] += 1
    return seats, models


def cards(
    events: list[dict[str, Any]], tickets: dict[str, dict[str, Any]], run_id: str | None = None
) -> dict[str, Any]:
    """Report cards per seat and per model, from the event log: points from each merged PR's
    outcome, and an F for each attempt that was dropped and taken over or never retaken, or
    reopened for a defect after it was put back. `run_id` is the run whose grade shows apart."""
    seats, models = tally(events, tickets, run_id)

    def finish(card: dict[str, Any]) -> dict[str, Any]:
        for es in card["judged"].values():
            for e in es:
                e["now"] = ours(e, run_id)
        items = judged(card["items"], card["judged"])
        now_pts = [i["points"] for i in items if i.pop("now") and i["points"] is not None]
        pts = [p for i in items if (p := i.pop("points")) is not None]
        for i in items:
            for k in ("seat", "model", "pr", "attempt", "deductions", "said", "parts", "review", "broke"):  # for `graded`
                i.pop(k, None)
        card = card | {"items": items}
        mean = sum(pts) / len(pts) if pts else None
        now_mean = sum(now_pts) / len(now_pts) if now_pts else None
        rounds = card["rounds"]
        return {
            **{
                k: card[k]
                for k in ("taken", "put", "dropped", "blocked", "done", "last")
            },
            "models": sorted(card["models"]),
            "merged": len(rounds),
            "mean_rounds": round(statistics.mean(rounds), 1) if rounds else None,
            "followups": card["followups"],
            "regressions": card["regressions"],
            "items": card["items"],
            "repeats": {c: ids for c, ids in card["defects"].items() if len(ids) > 1},
            "run_graded": len(now_pts),
            "run_grade": letter(now_mean),
            "graded": len(pts),
            "grade": letter(mean),
            "grade_points": round(mean, 2) if mean is not None else None,
            "median_minutes": round(statistics.median(card["minutes"].values()), 1)
            if card["minutes"]
            else None,
        }

    return {
        "seats": {k: finish(v) for k, v in sorted(seats.items())},
        "models": {k: finish(v) for k, v in sorted(models.items())},
        "prs": pr_lines(events, tickets, run_id),
    }


def whole_grades(events: list[dict[str, Any]], tickets: dict[str, dict[str, Any]]) -> None:
    """Give each ticket that was put back the grade of its newest attempt, every part of it: `fold` has only what the
    review of its last merged PR cost. An attempt nobody has graded yet shows none."""
    tries = Counter(str(e["id"]) for e in events if e["op"] in ("take", "reassign"))
    items = {
        (i["id"], i["seat"], i["attempt"]): i
        for card in tally(events, tickets)[0].values()
        for i in judged(card["items"], card["judged"])
    }
    for t in tickets.values():
        if t["state"] not in ("open", "taken"):
            got = items.get((t["id"], t["owner"], tries[t["id"]]), {})
            t |= {k: got.get(k) for k in ("points", "grade", "reason")}


def judged(
    items: list[dict[str, Any]], said: dict[tuple[str, str, int], list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    """A card's graded items with what a chief said of them: `said` has the grade and deduct events by ticket, seat
    and which attempt was the seat's newest. The item of that attempt is worth the average of its parts (`weigh`). It loses
    each deduction's points (never below 0), drops to 0 on an automatic F, or gets points back (never past 4). An attempt
    with no item (no merged PR, or the orchestrator's own) starts one, with no grade before a part has a letter, or from 4
    when points are taken off it. One that was only deducted from has the seat's next item instead."""
    out = [i | {"deductions": [*i["deductions"]], "said": {}} for i in items]
    found = []
    for (tid, seat, attempt), es in said.items():
        words = next((e for e in reversed(es) if e.get("what_happened")), {})
        later = [i for i in out if (i["id"], i["seat"]) == (tid, seat) and i["attempt"] >= attempt]
        item = min(later, key=lambda i: i["attempt"], default=None)
        if item is None or (words and item["attempt"] > attempt):
            item = {"id": tid, "seat": seat, "model": str(es[-1].get("model") or "?"), "pr": None, "attempt": attempt,
                    "points": None, "reason": "judged" if any(e.get("code") for e in es) else "not graded",
                    "deductions": [], "now": any(e.get("now") for e in es), "said": {}}  # fmt: skip
            out.append(item)
        item["said"] = words or item["said"]
        found.append((item, es))
    for item in out:
        weigh(item)
    for item, es in found:
        for e in (e for e in es if e.get("code")):
            if item["points"] is None:
                item["points"] = GRADES["A"]
            code = str(e["code"])
            if e.get("auto_f"):
                off, note = float(item["points"]), f"F: {code}"
            else:
                off = float(e.get("points") or 0)
                note = f"{-off:+g} {code}"
            item["points"] = round(min(GRADES["A"], max(0, item["points"] - off)), 2)
            item["reason"] = f"{item['reason']}, {note}"
            item["deductions"].append({"points": int(-off) if off.is_integer() else -off, "why": e.get("why") or e.get("text")})
    for item in out:
        item["grade"] = letter(item["points"])
    return out


def weigh(item: dict[str, Any]) -> None:
    """Set a card's item to the average of the parts its grader gave letters. Of a merged PR, what its review cost is one
    more part, and a regression comes off the whole. An attempt that failed stays an F."""
    said = item["parts"] = [*item["said"].get("parts", [])]
    if not said:
        return
    merged_ = item["pr"] is not None
    letters = ", ".join(f"{p['part']} {p['grade']}" for p in said)
    if merged_:
        said.insert(0, item["review"])
        item["reason"] = f"{item['reason']}, {letters}"
    elif item["points"] is None:
        item["reason"] = letters
    if merged_ or item["points"] is None:
        item["points"] = round(max(0, statistics.mean(p["points"] for p in said) - item.get("broke", 0)), 2)


def graded(
    events: list[dict[str, Any]], tickets: dict[str, dict[str, Any]], tid: str, agents: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Ticket `tid`'s entries for the grades table, one per attempt an agent made at it: its points, why each went or
    came back, and what the grader said of it. `agents` is the run's roster."""
    return [g for g, _ in graded_as(events, tickets[tid], agents)]


def every_grade(
    events: list[dict[str, Any]], tickets: dict[str, dict[str, Any]], tid: str, agents: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """`graded`, after each grade that a later one of the same attempt replaced, as it stood until then."""
    now_, old = graded_as(events, tickets[tid], agents), []
    grades = [(n, e) for n, e in enumerate(events) if str(e["id"]) == tid and e.get("what_happened")]
    for k, (_, e) in enumerate(grades):
        if any(said is e for _, said in now_):
            continue
        until = next(n for n, later in grades[k + 1 :] if later["for_seat"] == e["for_seat"])
        then = events[:until]
        old += [g | {"replaced": True} for g, said in graded_as(then, fold(then)[tid], agents) if said is e]
    return old + [g for g, _ in now_]


def graded_as(
    events: list[dict[str, Any]], t: dict[str, Any], agents: dict[str, dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Ticket `t`'s entries, each with the grade event whose words it has."""
    tid, out = t["id"], []
    own = [e for e in events if str(e["id"]) == tid]
    takes = [e for e in own if e["op"] in ("take", "reassign")]
    for seat, card in tally(own, {tid: t})[0].items():
        made = mistaken(events, seat)
        for i in sorted(judged(card["items"], card["judged"]), key=lambda i: i["attempt"]):
            got, said, took = t["marks"].get(str(i["pr"]), {}), i["said"], card["minutes"].get((tid, i["attempt"]))
            model, effort = plain_model(
                i["model"], takes[i["attempt"] - 1].get("effort") if i["attempt"] else agents.get(seat, {}).get("reasoning")
            )
            words = {k: said.get(k) for k in (*GRADE_WORDS, "what_happened")}
            out.append(({
                "agent": seat, "attempt": i["attempt"], "run": card["ran"].get((tid, i["attempt"])),
                "model": model, "effort": effort, "pr": i["pr"],
                "points": i["points"], "grade": i["grade"],
                "deductions": [d for d in i["deductions"] if d["points"] <= 0],
                "given_back": [d for d in i["deductions"] if d["points"] > 0],
                "parts": i["parts"], "plan": said.get("plan"),
                **words, "difficulty": words["difficulty"] or t["difficulty"],
                "graded_at": said.get("ts"),
                "fix_rounds": costly(t, str(i["pr"])) if got else 0,
                "followups": got.get("followups", 0),
                "regressions": got.get("regressions", 0) + sum(e["op"] == "regression" for e in card["judged"].get((tid, seat, i["attempt"]), [])),
                "mistakes": made[tid, i["attempt"]], "minutes": None if took is None else round(took),
            }, said))  # fmt: skip
    return out


def plain_model(model: str | None, effort: str | None = None) -> tuple[str, str | None]:
    """`model` without the effort some CLIs put at the end of its name, and the effort: gemini-4-neon-high is
    gemini-4-neon at high. `effort` is the seat's own, which a seat restarted on another model no longer has."""
    name = str(model or "?")
    effort = effort or next((x for x in ("low", "medium", "high", "xhigh") if name.endswith(f"-{x}")), None)
    return name.removesuffix(f"-{effort}"), effort


def mistaken(events: list[dict[str, Any]], seat: str, struck: bool = False) -> Counter[tuple[str, int]]:
    """How many mistakes the second AI called `seat` out for in each attempt, (ticket, which of its attempts): the last
    one the seat had started by then. `struck` counts those struck since too."""
    takes: Counter[str] = Counter()
    now_, during = None, []
    for e in events:
        if e["op"] in ("take", "reassign"):
            takes[str(e["id"])] += 1
            if seat == e.get("by" if e["op"] == "take" else "to"):
                now_ = (str(e["id"]), takes[str(e["id"])])
        elif e["op"] == "mistake":
            during.append(now_)
    made = zip(during, every_mistake(events, struck=True))
    return Counter(at for at, m in made if at and m["for_seat"] == seat and (struck or not m.get("struck")))


def letter(points: float | None) -> str | None:
    if points is None:
        return None
    return min(GRADES, key=lambda g: abs(GRADES[g] - points))


# ---------------------------------------------------------------------------------------- render


def local(ts: str) -> str:
    d = parse_ts(ts)
    return d.astimezone().strftime("%m-%d %H:%M") if d else "?"


def age(ts: str, at: datetime | None = None) -> str:
    d = parse_ts(ts)
    if not d:
        return "?"
    mins = int(((at or datetime.now(UTC)) - d).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 0)}m"
    if mins < 48 * 60:
        return f"{mins // 60}h {mins % 60:02d}m"
    return f"{mins // 1440}d"


def quiet_min() -> float:
    return float(os.environ.get("BOARD_QUIET_MIN") or 20)


def quiet(t: dict[str, Any], at: datetime) -> bool:
    d = parse_ts(t["last"]["ts"])
    return bool(
        t["state"] == "taken" and d and (at - d).total_seconds() / 60 >= quiet_min()
    )


def live_age(ts: str) -> str:
    """An age in the page, kept current by its script between rebuilds."""
    return f'<span data-since="{esc(ts)}">{age(ts)}</span>'


def live_quiet(t: dict[str, Any], at: datetime) -> str:
    """The quiet flag in the page: shown when due now, and switched on by its script once due.
    Only a taken ticket can be quiet, so any other state gets no flag for the script to switch on."""
    if t["state"] != "taken":
        return ""
    hidden = "" if quiet(t, at) else " hidden"
    return f'<span class="quiet" data-last="{esc(t["last"]["ts"])}"{hidden}> · quiet</span>'


def in_review(tickets: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """{seat: its ticket in review with the newest note}, for tickets whose PR is not recorded as
    merged: what a seat holding nothing is still working on."""
    waiting = [
        t for t in tickets.values() if t["state"] == "review" and not merged_pr(t)
    ]
    # last.ts is always now()'s fixed-width UTC text, so it sorts as text, as in `columns`
    return {t["owner"]: t for t in sorted(waiting, key=lambda t: t["last"]["ts"])}


def columns(tickets: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_order = sorted(tickets.values(), key=lambda t: (t["prio"], t["order"]))
    return {
        "taken": [t for t in by_order if t["state"] == "taken"],
        "waiting": [t for t in by_order if t["state"] == "waiting"],
        "blocked": [t for t in by_order if t["state"] == "blocked"],
        # a ticket that needs an outside PR waits under "later" until it is taken by name
        "ready": [t for t in by_order if ready(t, tickets) and not t["waits_on"]],
        "review": [t for t in by_order if t["state"] == "review"],
        "later": [
            t
            for t in by_order
            if t["state"] == "open" and (not ready(t, tickets) or t["waits_on"])
        ],
        "done": sorted(
            (t for t in by_order if t["state"] == "done"),
            key=lambda t: t["last"]["ts"],
            reverse=True,
        ),
    }


HEADINGS = {
    "taken": "Taken",
    "waiting": "Waiting on {human}",
    "blocked": "Blocked",
    "ready": "Ready to take",
    "review": "In review",
    "later": "Not ready yet",
    "done": "Done",
}



CLEAR = "Clear on GitHub"  # hooks/pr_queue.py's column: PRs GitHub is done with, newest first
NONE = '<div class="empty">none</div>'


def clear_line(e: dict[str, Any], v: dict[str, Any]) -> str:
    """One row of the "Clear on GitHub" column: when, the PR and head, what is left, whether the
    orchestrator was told, or that no ticket names the PR, so it is told nothing (hooks/pr_queue.py).
    Its repo too, when the rows are of more than one: PR numbers repeat."""
    named = (e.get("repo"), e.get("pr")) in v["on_ticket"]
    told = "orchestrator told" if e.get("key") in v["pinged"] else "not told yet" if named else "on no ticket: not told"
    of = f"{e['repo']} " if e.get("repo") and len({x.get("repo") for x in v["clear"]}) > 1 else ""
    return f"{local(e['ts'])} · {e.get('state')} · {of}{e['text']} · head {str(e.get('head'))[:10]} · {told}"


def headings() -> dict[str, str]:
    """The board's column headings, with the person's name in "Waiting on ..."."""
    return {k: h.format(human=human.name()) for k, h in HEADINGS.items()}


UNREAD: Any = (
    object()
)  # "read the tabs yourself", as opposed to None: they cannot be read


def board_view(
    run: Path, events: list[dict[str, Any]], live: Any = UNREAD
) -> dict[str, Any]:
    tickets = fold(events)
    seats = roster(run)
    st = store.store_for(run)
    said: dict[str, list[dict[str, Any]]] = {}  # ticket -> its comments, oldest first
    for c in st.comments() if st.pg else []:
        said.setdefault(c["ticket"], []).append(c)
    if live is UNREAD:
        live = live_tabs(run)
    rc = cards(events, tickets, st.run_id)
    whole_grades(events, tickets)
    at = datetime.now(UTC)
    now_held = {t["seat"]: t for t in tickets.values() if t["state"] == "taken"}
    reviewing = in_review(tickets)
    known = list(seats) + [s for s in rc["seats"] if s not in seats]
    renamed = renamed_tabs(roster_file(run).get("agents"), live)  # seat -> the tab it is in now
    seat_in = {tab: seat for seat, tab in renamed.items()}

    def open_now(name: str) -> bool:
        return live is not None and (name in live or renamed.get(name) in live)

    if live is None:
        order = known
    else:
        # open tabs first, in the session's tab order. A renamed tab is its seat's row, unless the
        # new name has tickets of its own: then both names show, as the record has both.
        order = []
        for tab in live:
            own = tab in rc["seats"] or tab in now_held
            name = tab if own or tab not in seat_in else seat_in[tab]
            if name not in order:
                order.append(name)
        order += [
            s
            for s in known
            if s not in order
            and s not in seat_in
            and (s in rc["seats"] or s in now_held)
        ]
    seat_rows = []
    empty = {
        "taken": 0,
        "put": 0,
        "dropped": 0,
        "blocked": 0,
        "done": 0,
        "merged": 0,
        "mean_rounds": None,
        "followups": 0,
        "regressions": 0,
        "items": [],
        "repeats": {},
        "run_graded": 0,
        "run_grade": None,
        "graded": 0,
        "grade": None,
        "grade_points": None,
        "median_minutes": None,
        "last": "",
        "models": [],
    }
    for tab in order:
        card = rc["seats"].get(tab) or empty
        seat_rows.append(
            {
                "seat": tab,
                "tab": renamed.get(tab)
                if open_now(tab) and tab not in (live or {})
                else None,
                "model": str(
                    seats.get(tab, {}).get("model")
                    or seats.get(renamed.get(tab, ""), {}).get("model")
                    or ",".join(card["models"])
                    or "-"
                ),
                # in review: no seat or taken_at; the renderers read only id, title, state, last
                "now": now_held.get(tab) or reviewing.get(tab),
                "quiet": bool(now_held.get(tab) and quiet(now_held[tab], at)),
                "live": None if live is None else open_now(tab),
                **card,
            }
        )
    mine = [e for e in events if ours(e, st.run_id)]
    for s in seat_rows:
        s["held"] = sum(e["op"] == "hold" and e.get("for_seat") == s["seat"] for e in mine)
    called = mistakes(run, events)
    for s in seat_rows:
        s["mistakes"] = sum(m["for_seat"] == s["seat"] for m in called)
    trunks = {e.get("repo"): e for e in mine if e["op"] == "trunk"}  # each repo's last
    home = str(roster_file(run).get("dir") or "")
    shown = {(e.get("repo"), e.get("pr")) for e in mine if e["op"] == "clear"}  # each PR once, not each row
    return {
        "run": run.name,
        "holds": holds_now(run, events),
        "mistakes": called,
        "broken": [e for e in trunks.values() if e.get("red")],
        "left_prs": left_prs(run, tickets, live),
        "at": at,
        "live": live,
        "gone": set() if live is None else {s for s in known if not open_now(s)},
        "tickets": tickets,
        "cols": columns(tickets),
        "clear": sorted((e for e in mine if e["op"] == "clear"), key=lambda e: e["ts"], reverse=True),
        "pinged": {e.get("key") for e in mine if e["op"] == "pinged"},
        # (repo, PR) of each clear row on one of the run's tickets: the rows the PR queue pings
        "on_ticket": {(r, n) for r, n in shown if r and watched_ticket(tickets.values(), n, r, home)},
        "seats": seat_rows,
        "models": rc["models"],
        "prs": rc["prs"],
        "events": events,
        "record": "Postgres" if st.pg else "tickets.jsonl",
        "comments": said,
    }


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def live_view_port(run: Path) -> int | None:
    """The port of the page that shows a lane's seats' browsers live, which lane-start writes in its lineup."""
    try:
        port = json.loads((run / "lineup.json").read_text()).get("live_view_port")
    except (OSError, ValueError, AttributeError):
        return None
    return port if isinstance(port, int) else None


def views(
    run: Path,
    events: list[dict[str, Any]],
    live: Any = UNREAD,
    *,
    server: bool = False,
    notice: str | None = None,
) -> tuple[str, str]:
    """board.md and board.html for these events. `server` is the board server's page: each ticket
    shows its comments and a box to add one, and `notice` (a POST's outcome) is one line on top."""
    v = board_view(run, events, live)
    v["server"], v["notice"], v["live_view"] = server, notice, live_view_port(run)
    return render_md(v), render_html(v)


def generated(path: Path) -> bool:
    """Whether a board.md was written by this tool (its first line is the generated heading)."""
    try:
        with path.open() as f:
            return f.readline().startswith("# Board, run ")
    except OSError:
        return False


def write_views(run: Path, md: str, page: str) -> None:
    """Write board.md and board.html; a hand-written board.md (an older run's) is moved aside first.
    A Postgres-backed run writes no views: its board server draws them from the store."""
    if not store.store_for(run).writes_views:
        return
    old = run / "board.md"
    if old.exists() and not generated(old):
        keep = run / "board.before-tickets.md"
        utc = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        old.rename(
            keep if not keep.exists() else run / f"board.before-tickets.{utc}.md"
        )
    write_atomic(run / "board.md", md)
    write_atomic(run / "board.html", page)


def render(run: Path, events: list[dict[str, Any]], live: Any = UNREAD) -> None:
    write_views(run, *views(run, events, live))


def merge_cells(card: dict[str, Any]) -> list[str]:
    """A card's merged PRs, mean review rounds, follow-ups and regressions, as table cells."""
    rounds = f"{card['mean_rounds']:g}" if card["mean_rounds"] is not None else "-"
    return [
        str(card["merged"]),
        rounds,
        str(card["followups"]),
        str(card["regressions"]),
    ]


def grade_cells(card: dict[str, Any]) -> list[tuple[str | None, int]]:
    """A card's grade and how many items it is the mean of: this run's, then all time."""
    return [(card["run_grade"], card["run_graded"]), (card["grade"], card["graded"])]


def grades(card: dict[str, Any]) -> str:
    """grade_cells as the end of a markdown table row."""
    return " | ".join(f"{g} ({n})" if g else "-" for g, n in grade_cells(card))


def pr_text(p: dict[str, Any]) -> str:
    """Who held a PR for its recorded rounds and why: "agent1: 2 fix; agent2: 1 rebase"."""
    return "; ".join(f"{seat}: {why}" for seat, why in p["held"].items()) or "none recorded"


def alerts(v: dict[str, Any]) -> list[tuple[str, str, str | None]]:
    """What needs someone now, worst first, as (kind, sentence, since when): a default branch that
    fails its checks, held seats, mistakes on tickets not done yet, questions for the person, PRs
    nobody is on, PRs past F_ROUNDS, tickets at FINDINGS_ALERT findings, tickets in review with no PR, and
    free seats beside ready work."""
    out: list[tuple[str, str, str | None]] = [("trunk", str(e["text"]), e["ts"]) for e in v["broken"]]
    for seat, rules in v["holds"].items():
        for e in rules.values():
            out.append(("held", f"{seat} is held: {e.get('text')}", e["ts"]))
    for m in v["mistakes"]:
        t = v["tickets"].get(str(m.get("about")))
        if t is None or t["state"] != "done":
            on = f" on {t['id']}" if t else ""
            again = f", time {m['times']}" if m["times"] > 1 else ""
            said = f"It answered: {m['answer']}" if m["answer"] else "No answer yet."
            text = f"mistake {m['n']}, {m['for_seat']}{on} ({m['kind']}{again}): {m['what']} The line: {m['quote']!r}. {said}"
            out.append(("answered" if m["answer"] else "mistake", " ".join(text.split()), m["ts"]))
    for t in v["cols"]["waiting"]:
        out.append(("ask", f"{t['id']} waits on {human.name()}: {t['last']['text']}", t["last"]["ts"]))
    for t in (t for t in v["cols"]["taken"] if t["ask"]):
        out.append(("ask", f"{t['id']} asks {human.name()}, {t['seat']} working on: {t['ask']['text']}", t["ask"]["ts"]))
    open_prs = [t for t in v["tickets"].values() if unmerged(t)]
    left = {t["id"] for t in v["left_prs"]}
    for t in open_prs:
        if t["id"] in left:
            out.append(("pr", f"PR {t['pr']} ({t['id']}) has no seat on it", t["last"]["ts"]))
        elif (t["seat"] or t["owner"]) in v["gone"]:
            out.append(("pr", f"PR {t['pr']} ({t['id']}): {t['seat'] or t['owner']}'s tab is closed", t["last"]["ts"]))
    for t in open_prs:
        n = rounds_of(t, t["pr"])
        if n >= F_ROUNDS:
            out.append(("pr", f"PR {t['pr']} ({t['id']}) is on review round {n}", None))
    for t in v["tickets"].values():
        if t["state"] != "done" and (msg := findings_alert(t)):
            out.append(("pr", msg, None))
    bare = [t["id"] for t in v["cols"]["review"] if not t["pr"]]
    if bare:
        out.append(("pr", f"in review with no PR: {', '.join(bare)}", None))
    free = [s["seat"] for s in v["seats"] if not s["now"] and s["live"] and s["seat"] not in (*chiefs(), "board")]
    if free and v["cols"]["ready"]:
        out.append(("free", f"{', '.join(free)} free, {plural(len(v['cols']['ready']), 'ticket')} ready", None))
    return out


def html_alerts(v: dict[str, Any]) -> str:
    rows = "".join(
        f'<li class="al-{kind}">{esc(text)}' + (f' <span class="mono">{live_age(ts)}</span>' if ts else "") + "</li>"
        for kind, text, ts in alerts(v)
    )
    if not rows:
        return ""
    n = len(alerts(v))
    return f'<section><h2>Needs attention <span>{n}</span></h2><ul class="alerts" id="alerts">{rows}</ul></section>'


def repeats(v: dict[str, Any]) -> list[str]:
    """Each defect class a seat has had on two or more tickets, as a sentence."""
    return [
        f"{s['seat']} repeats {c!r}: {', '.join(ids)}"
        for s in v["seats"]
        for c, ids in s["repeats"].items()
    ]


def merges(card: dict[str, Any]) -> str:
    """merge_cells joined as the middle of a markdown table row."""
    return " | ".join(merge_cells(card))


def ticket_line(t: dict[str, Any], v: dict[str, Any]) -> str:
    bits = [f"**{t['id']}** {t['title']}"]
    if t["state"] == "taken":
        gone = " (SEAT GONE: its tab is closed)" if t["seat"] in v["gone"] else ""
        bits.append(f"{t['seat']}{gone}, {age(t['taken_at'] or '')}")
    if t["pr"]:
        bits.append(f"PR {t['pr']}")
    if t["held_by"]:
        bits.append(f"held by {t['held_by']} (regression audit)")
    if t["grade"]:
        bits.append(f"grade {t['grade']} ({t['reason']})")
    if t["state"] == "open" and t["needs"] and not ready(t, v["tickets"]):
        bits.append("waits on " + ", ".join(waiting_on(t, v["tickets"])))
    if t["state"] == "open" and t["waits_on"]:
        bits.append("outside PR " + ", ".join(t["waits_on"]))
    last = t["last"]
    if last["text"] not in ("added",):
        bits.append(f"{local(last['ts'])} {last['by']}: {last['text']}")
    n = len(v["comments"].get(t["id"], []))
    if n:
        bits.append(f"{n} comment" + ("s" if n != 1 else ""))
    line = " · ".join(bits)
    if t["handoff"] and t["state"] != "done":
        line += f"\n  - handoff {handoff_line(t)}"
    return line


def seats_line(v: dict[str, Any]) -> str:
    """Where the seat list came from, in one sentence."""
    if v["live"] is None:
        return "Seats are the ones agents.json lists; the open tabs could not be read."
    gone = sorted(v["gone"] & {s["seat"] for s in v["seats"]})
    text = f"Seats are the {len(v['live'])} tabs open now."
    if gone:
        text += f" Gone (tab closed): {', '.join(gone)}."
    return text


def render_md(v: dict[str, Any]) -> str:
    out = [
        f"# Board, run {v['run']}",
        "",
        (
            f"Updated {v['at'].astimezone().strftime('%Y-%m-%d %H:%M %Z')}."
            + (
                " Drawn from the record on each request; the record is Postgres."
                if v["record"] == "Postgres"
                else " Rebuilt by board.py after every change; the record is tickets.jsonl."
            )
            + " Do not edit this file."
        ),
        "",
        seats_line(v),
        "",
        *(["## Needs attention", "", *(f"- {text}" for _, text, _ in alerts(v)), ""] if alerts(v) else []),
        "## Report cards",
        "",
        (
            "| Seat | Model | Now | Taken | Put | Done | Dropped | Blocked | Merged | Rounds"
            " | Follow-ups | Regressions | Grade, this run | Grade, all time | Median |"
        ),
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in v["seats"]:
        if s["now"]:
            review = " in review" if s["now"]["state"] == "review" else ""
            now_ = f"{s['now']['id']}{review} ({age(s['now']['last']['ts'])} since update)"
        else:
            now_ = "free"
        if s["quiet"]:
            now_ += " QUIET"
        if s["live"] is False:
            now_ += " · SEAT GONE"
        med = f"{s['median_minutes']:g}m" if s["median_minutes"] is not None else "-"
        if s["tab"]:
            now_ += f" · in tab {s['tab']}"
        if s["held"]:
            now_ += f" · held {plural(s['held'], 'time')}"
        if s["mistakes"]:
            now_ += f" · {plural(s['mistakes'], 'mistake')}"
        out.append(
            f"| {s['seat']} | {s['model']} | {now_} | {s['taken']} | {s['put']} | {s['done']} | {s['dropped']} | {s['blocked']} | {merges(s)} | {grades(s)} | {med} |"
        )
    out += [f"\n{line}" for line in repeats(v)]
    out += [
        "",
        "## Scores by model",
        "",
        (
            "| Model | Taken | Put | Done | Dropped | Merged | Rounds | Follow-ups | Regressions"
            " | Grade, this run | Grade, all time | Median |"
        ),
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, m in v["models"].items():
        med = f"{m['median_minutes']:g}m" if m["median_minutes"] is not None else "-"
        out.append(
            f"| {name} | {m['taken']} | {m['put']} | {m['done']} | {m['dropped']} | {merges(m)} | {grades(m)} | {med} |"
        )
    for title, now_ in (("Rounds by PR, this run", True), ("Rounds by PR, earlier runs", False)):
        rows = [p for p in v["prs"] if p["this_run"] is now_]
        if rows or now_:
            out += ["", f"## {title}", "", "| PR | Ticket | Seat | State | Rounds | Causes |", "|---|---|---|---|---|---|"]
            out += [f"| {p['pr']} | {p['id']} | {p['seat']} | {p['state']} | {p['rounds']} | {pr_text(p)} |" for p in rows]
    out += ["", f"## {CLEAR} ({len(v['clear'])})", ""]
    out += [f"- {clear_line(e, v)}" for e in v["clear"]] or ["(none)"]
    for key, heading in headings().items():
        rows = v["cols"][key][:25] if key == "done" else v["cols"][key]
        out += ["", f"## {heading} ({len(v['cols'][key])})", ""]
        out += [f"- {ticket_line(t, v)}" for t in rows] or ["(none)"]
    return "\n".join(out) + "\n"


CSS = """
:root{--bg:#f7f7f4;--panel:#ffffff;--line:#dedcd3;--fg:#1a1a17;--fg2:#57564f;--fg3:#85847b;
--taken:#2a78d6;--ready:#1b8f63;--review:#6250d6;--blocked:#c2410c;--waiting:#b7791f;--done:#6b6a62;--quiet:#c2410c;--held:#c81e1e;
--mono:"IBM Plex Mono",ui-monospace,Menlo,monospace;--sans:"IBM Plex Sans",system-ui,-apple-system,sans-serif}
@media (prefers-color-scheme:dark){:root{--bg:#151614;--panel:#1d1e1b;--line:#33342f;--fg:#efeee9;--fg2:#c2c1b6;--fg3:#8f8e85;
--taken:#4b93ec;--ready:#2fb47f;--review:#9085e9;--blocked:#f07a45;--waiting:#e0a43a;--done:#a3a298;--quiet:#f07a45;--held:#ff6b6b;color-scheme:dark}}
body{background:var(--bg);color:var(--fg);font:14px/1.45 var(--sans);margin:0}
.wrap{max-width:1280px;margin:0 auto;padding:20px max(16px,env(safe-area-inset-right,0px)) 48px max(16px,env(safe-area-inset-left,0px));display:grid;gap:22px}
h1{font-size:22px;margin:0;font-weight:600}h2{font-size:14px;margin:0 0 8px;font-weight:600;letter-spacing:.02em}
.sub{color:var(--fg2);margin:4px 0 0;font-family:var(--mono);font-size:12px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.chip{font:12px var(--mono);padding:2px 8px;border-radius:10px;border:1px solid var(--line);background:var(--panel)}
.chip b{font-weight:600}
.box{overflow-x:auto;background:var(--panel);border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:6px 9px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--fg2);font-weight:600;white-space:nowrap}
td.n{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
.mono{font-family:var(--mono);font-size:12px;color:var(--fg2)}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
.col{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 12px;min-width:0}
.col h2 span{color:var(--fg3);font-weight:400}
.t{border-left:3px solid var(--line);padding:5px 0 5px 9px;margin:6px 0;min-width:0;overflow-wrap:anywhere}
.t .id{font-family:var(--mono);font-weight:600}.t .meta{color:var(--fg2);font-size:12px;margin-top:2px}
.st-taken{border-color:var(--taken)}.st-ready{border-color:var(--ready)}.st-review{border-color:var(--review)}
.st-blocked{border-color:var(--blocked)}.st-waiting{border-color:var(--waiting)}.st-done{border-color:var(--done)}.st-later{border-color:var(--line)}
.quiet{color:var(--quiet);font-weight:600}
.alerts{list-style:none;margin:0;padding:0;display:grid;gap:6px;max-width:calc(100vw - 32px);position:relative;overflow-y:auto}
.alerts li{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--waiting);border-radius:4px;padding:6px 10px;overflow-wrap:anywhere}
.held,.alerts .al-held,.alerts .al-trunk,.alerts .al-mistake{border-color:var(--held);color:var(--held);font-weight:600}
.feed{list-style:none;margin:0;padding:0;font-size:12.5px}
.feed li{display:grid;grid-template-columns:7.5em 7em minmax(0,1fr);gap:8px;padding:4px 0;border-bottom:1px solid var(--line)}
.feed li>*{min-width:0;overflow-wrap:anywhere}
.empty{color:var(--fg3);font-size:12.5px}
.notice{margin:10px 0 0;padding:6px 10px;border:1px solid var(--line);border-left:3px solid var(--review);border-radius:4px;background:var(--panel);font-size:13px}
.more>summary{cursor:pointer;color:var(--fg3);font-size:12.5px;margin-top:6px}
.show{display:inline-block;margin-top:10px;font:12px var(--mono);padding:4px 12px;border:1px solid var(--line);border-radius:4px;background:var(--panel);color:var(--fg);text-decoration:none}
.cm{margin-top:4px;font-size:12.5px}
.cm summary{cursor:pointer;color:var(--fg2);font:12px var(--mono)}
.cm ol{list-style:none;margin:6px 0;padding:0;display:grid;gap:6px}
.cm li{border-top:1px solid var(--line);padding-top:4px;min-width:0}
.cm-body{white-space:pre-wrap;overflow-wrap:anywhere;margin-top:2px}
.cm form{display:grid;gap:6px;margin-top:6px}
.cm textarea{font:13px/1.4 var(--sans);color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:4px;padding:6px;resize:vertical;min-height:3.5em;width:100%;box-sizing:border-box}
.cm-said{margin:0;color:var(--fg2)}
.cm-said:empty{display:none}
.cm button{justify-self:start;font:12px var(--mono);padding:3px 10px;border:1px solid var(--line);border-radius:4px;background:var(--panel);color:var(--fg);cursor:pointer}
"""


def esc(x: Any) -> str:
    return html.escape(str(x if x is not None else ""))


def html_ticket(t: dict[str, Any], key: str, v: dict[str, Any]) -> str:
    meta = []
    if t["state"] == "taken":
        gone = (
            ' <span class="quiet">· seat gone</span>' if t["seat"] in v["gone"] else ""
        )
        meta.append(
            f"{esc(t['seat'])}{gone} · {live_age(t['taken_at'] or '')}{live_quiet(t, v['at'])}"
        )
    if t["pr"]:
        meta.append(f"PR {esc(t['pr'])}")
    if t["branch"]:
        meta.append(f'<span class="mono">{esc(t["branch"])}</span>')
    if key == "later" and waiting_on(t, v["tickets"]):
        meta.append("waits on " + esc(", ".join(waiting_on(t, v["tickets"]))))
    if t["state"] == "open" and t["waits_on"]:
        meta.append("outside PR " + esc(", ".join(t["waits_on"])))
    if t["held_by"]:
        meta.append(f"held by {esc(t['held_by'])} (regression audit)")
    if t["grade"]:
        meta.append(f"grade {esc(t['grade'])} ({esc(t['reason'])})")
    last = t["last"]
    note = (
        ""
        if last["text"] == "added"
        else f'<div class="meta">{esc(local(last["ts"]))} {esc(last["by"])}: {esc(last["text"])}</div>'
    )
    if t["handoff"] and t["state"] != "done":
        note += f'<div class="meta">handoff {esc(handoff_line(t))}</div>'
    return (
        f'<div class="t st-{key}" id="t-{esc(t["id"])}"><span class="id">{esc(t["id"])}</span>'
        f' {esc(t["title"])}<div class="meta">{" · ".join(meta)}</div>{note}'
        f'{html_comments(t, v) if v.get("server") else ""}</div>'
    )


def html_comments(t: dict[str, Any], v: dict[str, Any]) -> str:
    """A ticket's comments, folded, with the box that posts a new one to the board server."""
    return (
        f'<details class="cm">{html_said(v["comments"].get(t["id"], []))}'
        '<form method="post" action="/comment">'
        f'<input type="hidden" name="id" value="{esc(t["id"])}">'
        f'<textarea name="text" maxlength="{COMMENT_MAX}" required rows="3"'
        f' placeholder="Comment on {esc(t["id"])}; the seat on it is told"></textarea>'
        '<button>Add comment</button><p class="cm-said" role="status"></p></form></details>'
    )


def html_said(said: list[dict[str, Any]]) -> str:
    """One ticket's comments: the line that folds them, and the list."""
    n = len(said)
    summary = f"{n} comment" + ("s" if n != 1 else "") if n else "add a comment"
    items = "".join(
        f'<li><span class="mono">{esc(local(c["ts"]))} {esc(c["by"])}</span>'
        f'<div class="cm-body">{esc(c["body"])}</div></li>'
        for c in said
    )
    return f"<summary>{summary}</summary>" + (f"<ol>{items}</ol>" if items else "")


def html_grades(card: dict[str, Any]) -> str:
    return "".join(
        f'<td>{esc(g)} <span class="mono">({n})</span></td>' if g else "<td>-</td>"
        for g, n in grade_cells(card)
    )


def html_prs(v: dict[str, Any]) -> str:
    """The rounds-by-PR table: this run's PRs, then the earlier runs' folded."""

    def table(rows: list[dict[str, Any]]) -> str:
        body = "".join(
            f'<tr><td class="mono">{esc(p["pr"])}</td><td class="mono">{esc(p["id"])}</td>'
            f'<td>{esc(p["seat"])}</td><td>{p["state"]}</td><td class="n">{p["rounds"]}</td>'
            f"<td>{esc(pr_text(p))}</td></tr>"
            for p in rows
        )
        head = "<tr><th>PR</th><th>Ticket</th><th>Seat</th><th>State</th><th>Rounds</th><th>Causes</th></tr>"
        none = '<tr><td colspan="6" class="empty">no PRs yet</td></tr>'
        return f'<div class="box"><table>{head}{body or none}</table></div>'

    earlier = [p for p in v["prs"] if not p["this_run"]]
    fold_ = f'<details class="more"><summary>{len(earlier)} from earlier runs</summary>{table(earlier)}</details>'
    return table([p for p in v["prs"] if p["this_run"]]) + (fold_ if earlier else "")


def render_html(v: dict[str, Any]) -> str:
    counts = {k: len(rows) for k, rows in v["cols"].items()}
    chips = "".join(
        f'<span class="chip">{headings()[k].lower()} <b>{n}</b></span>'
        for k, n in counts.items()
    )
    seat_rows = []
    for s in v["seats"]:
        if s["now"]:
            now_ = f"<b>{esc(s['now']['id'])}</b> {esc(s['now']['title'][:60])}"
            review = "in review · " if s["now"]["state"] == "review" else ""
            now_ += f'<div class="mono">{review}{live_age(s["now"]["last"]["ts"])} since update'
            now_ += live_quiet(s["now"], v["at"]) + "</div>"
        else:
            now_ = '<span class="empty">free</span>'
        med = f"{s['median_minutes']:g}m" if s["median_minutes"] is not None else "-"
        gone = ' <span class="quiet">tab closed</span>' if s["live"] is False else ""
        if s["tab"]:
            gone = f' <span class="mono">in tab {esc(s["tab"])}</span>'
        if s["held"]:
            gone += f' <span class="held">held {plural(s["held"], "time")}</span>'
        if s["mistakes"]:
            gone += f' <span class="quiet">{plural(s["mistakes"], "mistake")}</span>'
        seat_rows.append(
            f'<tr><td><b>{esc(s["seat"])}</b>{gone}</td><td class="mono">{esc(s["model"])}</td><td>{now_}</td>'
            + "".join(
                f'<td class="n">{s[k]}</td>'
                for k in ("taken", "put", "done", "dropped", "blocked")
            )
            + "".join(f'<td class="n">{c}</td>' for c in merge_cells(s))
            + f'{html_grades(s)}<td class="n">{med}</td></tr>'
        )
    model_rows = []
    for name, m in v["models"].items():
        med = f"{m['median_minutes']:g}m" if m["median_minutes"] is not None else "-"
        model_rows.append(
            f'<tr><td class="mono">{esc(name)}</td>'
            + "".join(
                f'<td class="n">{m[k]}</td>'
                for k in ("taken", "put", "done", "dropped", "blocked")
            )
            + "".join(f'<td class="n">{c}</td>' for c in merge_cells(m))
            + f'{html_grades(m)}<td class="n">{med}</td></tr>'
        )
    again = "".join(f'<p class="sub quiet">{esc(line)}</p>' for line in repeats(v))
    lines = [f'<div class="t">{esc(clear_line(e, v))}</div>' for e in v["clear"]]
    rest = f'<details class="more"><summary>and {len(lines) - 20} more</summary>{"".join(lines[20:])}</details>'
    body = "".join(lines[:20]) + (rest if len(lines) > 20 else "")  # folded like Done, all on the page
    cols = [f'<section class="col"><h2>{CLEAR} <span>{len(lines)}</span></h2>{body or NONE}</section>']
    for key, heading in headings().items():
        rows = v["cols"][key][:20] if key in ("done", "later") else v["cols"][key]
        more = len(v["cols"][key]) - len(rows)
        body = (
            "".join(html_ticket(t, key, v) for t in rows)
            or '<div class="empty">none</div>'
        )
        if more > 0 and v.get("server"):
            # the rest fold away with their comment boxes, so every ticket can take a comment
            rest = "".join(html_ticket(t, key, v) for t in v["cols"][key][len(rows) :])
            body += f'<details class="more"><summary>and {more} more</summary>{rest}</details>'
        elif more > 0:
            body += f'<div class="empty">and {more} more in board.md</div>'
        cols.append(
            f'<section class="col"><h2>{heading} <span>{len(v["cols"][key])}</span></h2>{body}</section>'
        )
    feed = (
        "".join(
            f'<li><span class="mono">{esc(local(e["ts"]))}</span><span class="mono">{esc(e["by"])}</span>'
            f"<span><b>{esc(e['id'])}</b> {esc(secrets_hidden.hide(e.get('text') or OP_TEXT[e['op']]))}"
            + "</span></li>"
            for e in reversed([e for e in v["events"] if e["op"] not in UNSHOWN][-40:])
        )
        or '<li class="empty">no activity yet</li>'
    )
    merged = "<th>Merged</th><th>Rounds</th><th>Follow-ups</th><th>Regressions</th>"
    merged += "<th>Grade, this run</th><th>Grade, all time</th><th>Median</th>"
    head = f"<tr><th>Seat</th><th>Model</th><th>Now</th><th>Taken</th><th>Put</th><th>Done</th><th>Dropped</th><th>Blocked</th>{merged}</tr>"
    mhead = f"<tr><th>Model</th><th>Taken</th><th>Put</th><th>Done</th><th>Dropped</th><th>Blocked</th>{merged}</tr>"
    updated = v["at"].astimezone().strftime("%Y-%m-%d %H:%M %Z")
    notice = (
        f'<p class="notice" role="status">{esc(v["notice"])}</p>' if v.get("notice") else ""
    )
    buttons = '<a class="show" href="/master">Show master board</a>' if v.get("server") else ""
    if v.get("server") and v.get("live_view"):
        # every way in, the sandbox service's <id>.localhost too, is a tunnel to this port of 127.0.0.1
        buttons += f' <a class="show" href="http://127.0.0.1:{v["live_view"]}/" target="_blank" rel="noopener">Show live view</a>'
    if v.get("server"):
        # drawn again unless a comment is being written or read, or a column's folded tickets are
        # open; after a POST without the script the page lands on the ticket (its #t-ID), and the
        # outcome in the query is dropped so it is shown once
        reload = (
            f"const RELOAD={RELOAD_S * 1000};\n"
            "if(location.search||location.hash)history.replaceState(null,'',location.pathname);"
            + LIVE_JS
        )
        # landing on a ticket opens its fold (if it is past a column's first 20) and its
        # comments, so the one just posted shows; the open list holds the reload (busy) until it
        # is closed
        restore = (
            "const at=location.hash&&document.getElementById(location.hash.slice(1));\n"
            "if(at){const more=at.closest('details.more');if(more)more.open=true;"
            "const cm=at.querySelector('details.cm');if(cm)cm.open=true;"
            "at.scrollIntoView({block:'center'})}"
            "else try{const y=sessionStorage.getItem('board-y');if(y)scrollTo(0,+y)}catch(e){}"
        )
    else:
        reload = (
            "setTimeout(()=>{try{sessionStorage.setItem('board-y',String(scrollY))}catch(e){}"
            f"location.reload()}},{RELOAD_S * 1000});"
        )
        restore = "try{const y=sessionStorage.getItem('board-y');if(y)scrollTo(0,+y)}catch(e){}"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Board {esc(v["run"])}</title>
<link rel="stylesheet" referrerpolicy="no-referrer" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;600&display=swap">
<style>{CSS}</style></head><body><div class="wrap">
<header><h1>Board · run {esc(v["run"])}</h1>
<p class="sub">updated {esc(updated)} · reloads every {RELOAD_S}s · record: {esc(v["record"])}</p>
<p class="sub">{esc(seats_line(v))}</p>
<div class="chips">{chips}</div>{buttons}{notice}</header>
<section><h2>Report cards</h2><div class="box"><table>{head}{"".join(seat_rows) or '<tr><td colspan="10" class="empty">no seats yet</td></tr>'}</table></div>{again}</section>
<section><h2>Scores by model</h2><div class="box"><table>{mhead}{"".join(model_rows) or '<tr><td colspan="8" class="empty">no tickets taken yet</td></tr>'}</table></div></section>
<section><h2>Rounds by PR</h2>{html_prs(v)}</section>
<div class="cols">{"".join(cols)}</div>
<section class="col"><h2>Activity</h2><ul class="feed">{feed}</ul></section>
{html_alerts(v)}
</div><script>
const mins=s=>Math.max(0,Math.floor((Date.now()-Date.parse(s))/60000));
const ago=m=>m<60?m+'m':m<2880?Math.floor(m/60)+'h '+String(m%60).padStart(2,'0')+'m':Math.floor(m/1440)+'d';
function draw(){{
{ALERTS_JS}
document.querySelectorAll('[data-since]').forEach(e=>{{if(!isNaN(Date.parse(e.dataset.since)))e.textContent=ago(mins(e.dataset.since))}});
document.querySelectorAll('[data-last]').forEach(e=>{{if(mins(e.dataset.last)>={quiet_min():g})e.hidden=false}})}}
draw();
{restore}
{reload}
</script></body></html>
"""


def cmd_show(run: Path, args: argparse.Namespace) -> int:
    """`show` prints the board; `show ID` one ticket: its row, its notes and its handoff."""
    events, bad = read_events(run)
    tickets = fold(events)
    whole_grades(events, tickets)
    if bad:  # what is shown may be missing what those lines held
        print(f"{bad} unreadable lines in tickets.jsonl", file=sys.stderr)
    if getattr(args, "id", None):
        t = ticket(tickets, args.id)
        if args.json:
            print(json.dumps(t, indent=2, default=str))
            return 0
        print(f"{ticket_line(t, board_view(run, events))} · {t['state']}")
        for e in events:
            if e.get("op") == "note" and e.get("id") == t["id"]:
                print(f"  - note {local(e['ts'])} {e['by']}: {e.get('text') or ''}")
        if r := t["ran"]:
            on = f" on {r['head'][:10]}{' (dirty)' if r.get('dirty') else ''}" if r.get("head") else ""
            print(f"  - ran {local(r['ts'])} {r['by']}{on}: {secrets_hidden.hide(r.get('text') or '')}")
        if t["handoff"] and t["state"] == "done":  # ticket_line shows it for the rest
            print(f"  - handoff {handoff_line(t)}")
        for g in graded(events, tickets, t["id"], roster(run)):
            print("\n".join(entry_lines(g, f"{g['agent']}, {g['model']}")))
        return 0
    if args.json:
        print(
            json.dumps(
                {"tickets": list(tickets.values()), "unreadable_lines": bad},
                indent=2,
                default=str,
            )
        )
        return 0
    v = board_view(run, events)
    print(render_md(v), end="")
    return 0


def cmd_cards(run: Path, args: argparse.Namespace) -> int:
    events, _ = read_events(run)
    tickets = fold(events)
    if args.json:
        print(json.dumps(cards(events, tickets, store.store_for(run).run_id), indent=2))
        return 0
    v = board_view(run, events)
    text = render_md(v)
    first = f"\n## {next(iter(headings().values()))} ("  # the ticket columns follow the cards
    print(text[text.index("## Report cards") : text.index(first)])
    print("\n".join(round_gaps([p for p in v["prs"] if p["this_run"]], tickets)))
    mine = store.store_for(run).run_id
    ended = {e["id"] for e in events if e["op"] in ("put", "done", "block") and ours(e, mine)}
    if bare := [t["id"] for t in tickets.values() if t["state"] in ("done", *BLOCKED) and t["id"] in ended and ungraded(t)]:
        print(f"Not graded yet: {', '.join(bare)} (board grade)")
    return 0


def of_plan(plan: dict[str, Any]) -> str:
    """A plan's own grade as text, and what it counts as where the person graded the whole run it is of."""
    points = plan.get("points")
    total = plan.get("total", points)
    more = "" if total == points else f"; with {human.name()}'s grade of the run this counts as {total:g}"
    return f"{plan['grade']}, {plan['why']}{more}"


def entry_lines(g: dict[str, Any], whose: str) -> list[str]:
    """One entry of the grades table as text."""
    about = [f"PR {g['pr']}" if g["pr"] else "", f"{g['effort']} effort" if g["effort"] else "", g["work"], g["difficulty"]]
    worth = f"{g['grade']} ({g['points']:g})" if g["grade"] else "not graded,"
    if g.get("counted") is False:  # from before parts had letters
        worth += ", not counted: nobody gave it,"
    out = [f"  - {worth} {whose}: {', '.join(filter(None, about)) or 'nothing said of it'}"]
    if own := g.get("person"):
        out.append(f"    {human.name()}'s own grade: {letter(own['points'])}{', ' + own['why'] if own['why'] else ''}; "
                   f"with it this counts as {g['total']:g}")
    out += [f"    {p['part']}: {p['grade']}, {p['why']}" for p in g.get("parts") or []]
    if g.get("plan"):
        out.append(f"    its plan: {of_plan(g['plan'])}")
    out += [f"    {k.replace('_', ' ')}: {g[k]}" for k in ("strengths", "weaknesses", "what_happened") if g[k]]
    return out + [f"    {d['points']:+g}{' in ' + d['part'] if d.get('part') else ''}: {d['why']}"
                  for d in (*g["deductions"], *g["given_back"])]  # fmt: skip


def cmd_models(run: Path, args: argparse.Namespace) -> int:
    if args.model:  # a roster's name can end in the effort, which the shared grades keep apart
        args.model = plain_model(args.model)[0]
    said = {k: getattr(args, k) for k in ("good_at", "bad_at") if getattr(args, k)}
    if said:
        return say_of_model(run, args.model, said, seat_of(args, run))
    every = store.store_for(run).master()
    got = [m for m in every if args.model in (None, m["model"])]
    if args.json:
        print(json.dumps(got, indent=2, ensure_ascii=False))
    elif not every:
        print("No grades from other lanes yet; `board cards` has this board's own, by model.")
    elif not got:
        raise BoardError(f"no lane has graded {args.model!r}; one of: {', '.join(m['model'] for m in every)}")
    for m in [] if args.json else got:
        n = m["metrics"]
        print(f"{m['model']}: {letter(m['average'])} ({m['average']:.1f}) over {plural(m['tickets'], 'ticket')}; "
              f"{plural(n['fix_rounds'], 'fix round')}, {plural(n['regressions'], 'regression')}, "
              f"{plural(n['mistakes'], 'mistake')}, {n['median_minutes'] or '?'} minutes a ticket")
        if n.get("prs"):
            print(f"  its work on PRs: {letter(n['pr_average'])} ({n['pr_average']:.1f}) over {n['prs']}")
        if n.get("others"):
            print(f"  its work with no PR: {letter(n['other_average'])} ({n['other_average']:.1f}) over {n['others']}")
        if m.get("work"):
            print(f"  by type: {', '.join(f'{w['work']} {worth_of(w['average'], w['pieces'])}' for w in m['work'])}")
        for k in ("good_at", "bad_at"):  # what each run said, one per line, the newest first
            newest, *earlier = (m[k] or "nobody has said yet").splitlines()
            print(f"  {k.replace('_', ' ')}: {newest}")
            if args.model:
                print("".join(f"    {s}\n" for s in earlier), end="")
            elif earlier:
                print(f"    and {len(earlier)} earlier: board models {m['model']}")
        for g in m["results"] if args.model else []:
            print("\n".join(entry_lines(g, f"{g['lane']} {g['ticket']}")))
    return 0


def worth_of(average: float, pieces: int) -> str:
    """An average in words: "B (2.5) over 3"."""
    return f"{letter(average)} ({average:.1f}) over {pieces}"


def cmd_work(run: Path, args: argparse.Namespace) -> int:
    """The types of work every lane grades under; with WORK, who did it and how it went; with --into, one name for two."""
    name = type_name(args.work)
    if args.into:
        seat, into = seat_of(args, run), type_name(args.into)
        chief(seat, "puts two types of work together")
        if not name:
            raise BoardError(f'name the type that is "{into}" too: board work "<name>" --into "{into}"')
        pg_store(run).sort_work(name, into, seat)
        print(f'"{name}" is "{into}" from now on, in every lane\'s grades and the ones before')
        if into not in [t["work"] for t in types_of(store.store_for(run).master())]:
            print(f'nobody has graded under "{into}" before: if that is a slip, put it into the type you meant')
        return 0
    every = store.store_for(run).master()
    types = types_of(every)
    if not types:
        print("No types of work from other lanes yet: name what you grade with `board grade --work`, and say what it "
              "covers with --means.")
        return 0
    got = [t for t in types if name in ("", t["work"])]
    if not got:
        raise BoardError(f"no lane has graded {name!r}; one of: {', '.join(sorted(t['work'] for t in types))}")
    for t in got:
        print(f"{t['work']} ({plural(t['pieces'], 'piece')}): {t['means'] or 'nobody has said what it covers'}")
        print(f"  {', '.join(f'{m} {worth_of(average, n)}' for m, average, n in t['models'])}")
    order = [m for m, _, _ in got[0]["models"]] if name else []
    for m in sorted((m for m in every if m["model"] in order), key=lambda m: order.index(m["model"])):
        for g in m["results"]:
            if name in (type_name(g["work"]), (g.get("plan") or {}).get("work")):
                print("\n".join(entry_lines(g, f"{m['model']}, {g['lane']} {g['ticket']}")))
    return 0


def say_of_model(run: Path, model: str | None, said: dict[str, str], seat: str) -> int:
    """What `model` is good or bad at, for every lane: a note of the team's, which the Mac's copy gathers."""
    chief(seat, "says what a model is good at")
    st = pg_store(run)
    known = {m["model"] for m in st.master()} | {plain_model(a.get("model"), a.get("reasoning"))[0] for a in roster(run).values()}
    if model not in known:
        raise BoardError(f"no model {model!r}; one of: {', '.join(sorted(known))}")
    said = {k: secrets_hidden.hide(one_line(v, k, sys.maxsize)) for k, v in said.items()}
    for k, v in said.items():
        st.say_of_model(model, k, v, seat)
    print(f"{model}: said for every lane ({', '.join(k.replace('_', ' ') for k in said)})")
    return 0


def round_gaps(prs: list[dict[str, Any]], tickets: dict[str, dict[str, Any]]) -> list[str]:
    """The PRs with more review rounds on GitHub than the record has, one line each: a merged PR by
    its stored outcome, an open one read from GitHub now."""
    missing, unread = [], []
    for p in prs:
        t, github = tickets[p["id"]], 0
        if p["state"] == "merged":
            github = reviewed(t, p["pr"])
        elif p["state"] == "open":
            try:
                github = pr_facts(int(p["pr"]), workdir(t), t.get("repo"))["rounds"]
            except BoardError as e:
                unread.append(f"Not compared with GitHub: PR {p['pr']} ({e})")
        n = unrecorded(t, p["pr"], github)
        if n:
            missing.append(f"PR {p['pr']} ({p['id']}): {plural(n, 'round')} missing from the record")
    return (missing or [] if unread else missing or ["No rounds missing."]) + unread


def cmd_render(run: Path, args: argparse.Namespace) -> int:
    if not run.is_dir():
        raise BoardError(f"run folder {run} is missing")
    if not store.store_for(run).writes_views:
        print("this run's board is drawn from Postgres by its board server; nothing to render")
        return 0
    with locked(run):
        render(run, read_events(run)[0])
    print(run / "board.html")
    return 0


def cmd_watch(run: Path, args: argparse.Namespace) -> int:
    if not run.is_dir():
        raise BoardError(f"run folder {run} is missing")
    (run / "locks").mkdir(parents=True, exist_ok=True)
    with (run / "locks" / "watch.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(f"{run.name}: already being watched")
            return 0
        unseen = [("", "")]  # never equal to a real reading
        seen: list[tuple[str, str]] | None = unseen
        while run.is_dir():
            try:  # every step of a poll reads the store, and Postgres may be restarting
                tabs, over = live_reading(run)
                if over:
                    print(
                        f"{run.name}: its session is closed and another run has the one"
                        " with its label; no longer watching",
                        flush=True,
                    )
                    break
                # tab order is part of the reading: the board lists seats in it
                reading = None if tabs is None else list(tabs.items())
                if reading != seen:
                    with locked(run):
                        for line in sync_roster(run, tabs) if tabs else []:
                            print(
                                f"{datetime.now().strftime('%H:%M:%S')} {line}",
                                flush=True,
                            )
                        md = run / "board.md"
                        if not md.exists() or generated(
                            md
                        ):  # a hand-written board stays
                            render(run, read_events(run)[0], tabs)
                    seen = reading  # only once the views for this reading are written
            except (BoardError, OSError, pg.PgError) as e:
                print(f"watch: {e}", file=sys.stderr, flush=True)
                seen = unseen  # try again on the next poll
            if args.once:
                break
            time.sleep(max(args.every, 2))
    return 0


# --------------------------------------------------------------------------------------- recover


def git(path: str | Path, *args: str) -> str | None:
    r = subprocess.run(
        ["git", "-C", str(path), *args], check=False, capture_output=True, text=True
    )
    return r.stdout.strip() if r.returncode == 0 else None


def list_worktrees(repo: Path) -> list[dict[str, Any]]:
    out = git(repo, "worktree", "list", "--porcelain")
    if out is None:
        raise BoardError(f"{repo} is not a git repository")
    rows = []
    for i, block in enumerate(out.split("\n\n")):
        d: dict[str, str] = {}
        for ln in block.splitlines():
            key, _, value = ln.partition(" ")
            d[key] = value
        if i == 0 or "worktree" not in d or "prunable" in d or "bare" in d:
            continue
        rows.append(
            {
                "path": d["worktree"],
                "branch": d.get("branch", "").removeprefix("refs/heads/") or None,
            }
        )
    return rows


def git_touched(path: str) -> float | None:
    """When git last wrote the worktree's index or HEAD."""
    try:
        text = (Path(path) / ".git").read_text()
        gitdir = Path(text.split("gitdir:", 1)[1].strip())
    except (OSError, IndexError):
        return None
    if not gitdir.is_absolute():
        gitdir = (Path(path) / gitdir).resolve()
    times = [
        p.stat().st_mtime for p in (gitdir / "index", gitdir / "HEAD") if p.exists()
    ]
    return max(times) if times else None


def session_cwds(projects: Path, since: float | None) -> list[dict[str, Any]]:
    """For each top-level Claude session file: its id, mtime, first and last cwd, every cwd."""
    out = []
    for f in projects.glob("*/*.jsonl"):
        try:
            mtime = f.stat().st_mtime
            if since and mtime < since:
                continue
            data = f.read_bytes()
        except OSError:
            continue
        cwds = []
        for m in CWD.finditer(data):
            try:
                cwd = json.loads(b'"' + m.group(1) + b'"')  # undo \" and \\ escapes
            except ValueError:
                continue
            cwds.append(cwd)
        if cwds:
            out.append(
                {
                    "session": f.stem,
                    "mtime": mtime,
                    "first": cwds[0],
                    "last": cwds[-1],
                    "all": set(cwds),
                }
            )
    return out


def inside(cwd: str, path: str) -> bool:
    return cwd == path or cwd.startswith(path.rstrip("/") + "/")


def pr_states(repo: Path) -> dict[str, dict[str, Any]] | None:
    r = (
        subprocess.run(
            [
                "gh",
                "pr",
                "list",
                "--state",
                "all",
                "--limit",
                PR_LIMIT,
                "--json",
                "number,state,headRefName,headRefOid",
            ],
            cwd=repo,
            check=False,
            capture_output=True,
            text=True,
        )
        if _have("gh")
        else None
    )
    if r is None or r.returncode != 0:
        return None
    try:
        prs = json.loads(r.stdout)
    except ValueError:
        return None
    best: dict[str, dict[str, Any]] = {}
    rank = {"OPEN": 3, "MERGED": 2, "CLOSED": 1}  # an open PR on a reused branch wins
    for p in prs:
        b = p.get("headRefName") or ""
        if b and (
            b not in best or rank.get(p["state"], 0) > rank.get(best[b]["state"], 0)
        ):
            best[b] = p
    return best


def _have(cmd: str) -> bool:
    return any(
        (Path(d) / cmd).is_file()
        for d in os.environ.get("PATH", "").split(os.pathsep)
        if d
    )


def recover(
    repo: Path, since: float | None, base: str, projects: Path
) -> list[dict[str, Any]]:
    worktrees = list_worktrees(repo)
    base_sha = git(repo, "rev-parse", "--verify", "-q", f"{base}^{{commit}}")
    if not base_sha:
        raise BoardError(
            f"--base {base!r} is not a ref in {repo}; pass the main branch's ref"
        )
    prs = pr_states(repo)
    sessions = session_cwds(projects, since) if projects.is_dir() else []
    found = []
    for w in worktrees:
        path = w["path"]
        if not Path(path).is_dir():
            continue
        mine = [s for s in sessions if any(inside(c, path) for c in s["all"])]
        touched = git_touched(path)
        if since and not mine and (touched or 0) < since:
            continue
        status = git(path, "status", "--porcelain")
        dirty = len(status.splitlines()) if status else 0
        ahead_s = git(path, "rev-list", "--count", f"{base_sha}..HEAD")
        ahead = int(ahead_s) if ahead_s and ahead_s.isdigit() else 0
        # pushed: the branch's own ref on the remote holds HEAD (its upstream may be origin/main)
        remote = base.split("/", 1)[0] if "/" in base else "origin"
        theirs = f"refs/remotes/{remote}/{w['branch']}" if w["branch"] else None
        unpushed_s = (
            git(path, "rev-list", "--count", f"{theirs}..HEAD")
            if theirs and git(path, "rev-parse", "--verify", "-q", theirs) is not None
            else None
        )
        pr = (prs or {}).get(w["branch"] or "")
        state = pr["state"] if pr else (None if prs is not None else "unknown")
        # a merged or closed PR settles the branch only when HEAD has nothing past that PR's head
        settled = (
            state in ("MERGED", "CLOSED")
            and bool(pr.get("headRefOid"))
            and git(path, "merge-base", "--is-ancestor", "HEAD", pr["headRefOid"])
            is not None
        )
        if not dirty and not (ahead and not settled):
            continue
        last = (git(path, "log", "-1", "--format=%h%x09%cI%x09%s") or "").split("\t")
        best = (
            max(mine, key=lambda s: s["mtime"]) if mine else None
        )  # the newest session
        ended = bool(best and inside(best["last"], path))
        found.append(
            {
                "worktree": path,
                "branch": w["branch"],
                "dirty": dirty,
                "ahead": ahead,
                "pushed": None if unpushed_s is None else unpushed_s == "0",
                "pr": pr["number"] if pr else None,
                "pr_state": state.lower() if state else None,
                "last_commit": {"sha": last[0], "at": last[1], "subject": last[2]}
                if len(last) == 3
                else None,
                "session": None
                if not best
                else {
                    "id": best["session"],
                    "at": datetime.fromtimestamp(best["mtime"], UTC).isoformat(
                        timespec="seconds"
                    ),
                    "ended_there": bool(ended),
                    "resume": f"cd {shlex.quote(best['first'])} && claude --resume {best['session']}",
                },
            }
        )
    return sorted(
        found, key=lambda r: (r["session"] or {}).get("at") or "", reverse=True
    )


def cmd_recover(run: Path | None, args: argparse.Namespace) -> int:
    repo = Path(args.repo).expanduser().resolve()
    since = None
    if args.since:
        try:
            since = datetime.fromisoformat(args.since).astimezone().timestamp()
        except ValueError:
            raise BoardError(f"--since {args.since!r} is not a date (YYYY-MM-DD)")
    base = args.base or default_base(repo)
    rows = recover(repo, since, base, Path(args.projects).expanduser())
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print(f"{len(rows)} worktrees with unfinished work in {repo}")
        for r in rows:
            pr = (
                f"PR {r['pr']} {r['pr_state']}"
                if r["pr"]
                else f"no PR{' (gh failed)' if r['pr_state'] == 'unknown' else ''}"
            )
            pushed = {True: "pushed", False: "not all pushed", None: "never pushed"}[
                r["pushed"]
            ]
            print(
                f"\n{r['branch'] or '(detached)'}  ·  {r['dirty']} changed files · {r['ahead']} commits past {base} · {pushed} · {pr}"
            )
            print(f"  worktree: {r['worktree']}")
            if r["last_commit"]:
                c = r["last_commit"]
                print(f"  last commit: {c['sha']} {local(c['at'])} {c['subject'][:80]}")
            s = r["session"]
            if s:
                print(
                    f"  session: {s['id']} last active {local(s['at'])}{' (ended there)' if s['ended_there'] else ' (visited)'}"
                )
                print(f"  resume: {s['resume']}")
    if args.add:
        if run is None:
            raise BoardError("--add needs --run (or TEAM_RUN)")
        seat = seat_of(args, run)

        def build(tickets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
            # one take-over per worktree (compared resolved) and per branch still being worked
            have = {
                str(Path(t["worktree"]).resolve())
                for t in tickets.values()
                if t["worktree"]
            }
            live = {
                t["branch"]
                for t in tickets.values()
                if t["branch"] and t["state"] != "done"
            }
            new, taken_ids = [], set(tickets)
            for r in rows:
                if str(Path(r["worktree"]).resolve()) in have or (
                    r["branch"] and r["branch"] in live
                ):
                    continue
                tid = next_id({k: {} for k in taken_ids})
                taken_ids.add(tid)
                what = (
                    f"{r['dirty']} changed files, {r['ahead']} commits past {base}"
                )
                if r["session"]:
                    what += f"; last session {r['session']['id']} ({r['session']['resume']})"
                new.append(
                    event(
                        seat,
                        "add",
                        tid,
                        title=f"Take over {r['branch'] or Path(r['worktree']).name}",
                        prio=0,
                        branch=r["branch"],
                        worktree=r["worktree"],
                        pr=r["pr"],
                    )
                )
                new.append(event(seat, "note", tid, text=what[:300]))
            return new

        added = [e for e in change(run, build) if e["op"] == "add"]
        print(  # stdout stays one JSON document under --json
            f"\nput {len(added)} take-over tickets on the board",
            file=sys.stderr if args.json else sys.stdout,
        )
    return 0


# ------------------------------------------------------------------------------------------ main


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="board.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--run", help="run folder (default: env TEAM_RUN)")
    p.add_argument("--seat", help="who is acting (default: env TEAM_SEAT)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def command(name: str, help: str, seat: bool = True) -> argparse.ArgumentParser:
        c = sub.add_parser(name, help=help)
        c.set_defaults(verb=c)  # main() reports what is left over with this verb's usage
        if seat:  # before or after the subcommand; SUPPRESS keeps a value given before it. Read-only verbs ignore it
            c.add_argument("--seat", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        c.add_argument("--run", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return c

    def place(c: argparse.ArgumentParser) -> None:
        c.add_argument("--branch")
        c.add_argument("--worktree")
        c.add_argument("--pr", type=int)
        c.add_argument("--repo", help="OWNER/NAME of the PR's repository")

    c = command("watch", "keep the seats and the views in step with the open tabs")
    c.add_argument("--every", type=float, default=10)
    c.add_argument("--once", action="store_true")
    c = command("add", "put a new ticket on the board")
    c.add_argument(
        "title",
        help="the title; `-` reads it from stdin, so text from outside (a Linear issue's title) "
        "never passes through the shell: board add --id ENG-42 - <<'TITLE'",
    )
    c.add_argument("--id")
    c.add_argument("--needs", help="ticket ids, comma separated")
    c.add_argument("--prio", type=int, default=50, help="lower is sooner (default 50)")
    c.add_argument("--spec")
    c.add_argument(
        "--followup-of", help="the ticket whose leftover review findings this fixes"
    )
    c.add_argument("--class", dest="cls", help="its step class in team.toml, which sets its rung")
    c.add_argument("--difficulty", help="how hard it is, in your own words, for its grade")
    place(c)
    c = command("import-epic", "one ticket per spec in an epic folder")
    c.add_argument("folder")
    c = command("take", "claim a ticket (the first ready one when no ID)")
    c.add_argument("id", nargs="?")
    c.add_argument(
        "--outside-merged",
        action="store_true",
        help="the outside PRs the named ticket needs are merged (you checked)",
    )
    c = command("note", "one line of progress")
    c.add_argument("id")
    c.add_argument("text", nargs="?")
    c.add_argument("--spec", help="a new spec for the ticket (orchestrator or the person)")
    c.add_argument("--class", dest="cls", help="change its step class (orchestrator or the person)")
    place(c)
    c = command("put", "hand a taken ticket back: review, or done with --done")
    c.add_argument("id")
    c.add_argument("note", nargs="?")
    c.add_argument("--pr", type=int)
    c.add_argument("--repo", help="OWNER/NAME of the PR's repository")
    c.add_argument("--done", action="store_true")
    c = command("drop", "put a taken ticket back unfinished")
    c.add_argument("id")
    c.add_argument("why")
    c = command("block", "put a ticket back blocked, or waiting on the person with --human")
    c.add_argument("id")
    c.add_argument("why")
    c.add_argument("--human", action="store_true")
    c.add_argument("--keep", action="store_true", help="with --human: its seat works on, so it stays taken")
    c = command("done", "close a ticket")
    c.add_argument("id")
    c.add_argument("note", nargs="?")
    c = command("reopen", "send a ticket back to open, with why")
    c.add_argument("id")
    c.add_argument("why")
    c.add_argument("--defect", action="store_true", help="its work was wrong: costs the grade")
    c = command("ran", "run something for real in the ticket's worktree, and record it")
    c.add_argument(
        "--bg",
        action="store_true",
        help="run it detached, log to RUN/ran/, and message the seat whether it passed when it ends",
    )
    c.add_argument("id")
    c.add_argument("command", nargs=argparse.REMAINDER, help="the command; its options are its own")
    c = command("bg", "run any command detached in the ticket's worktree or scratch; a message says when it ends")
    c.add_argument("id")
    c.add_argument("command", nargs=argparse.REMAINDER, help="the command; its options are its own")
    c = command("worktree-rm", "owner, or the orchestrator for a tree whose creator is gone: remove a done ticket's clean worktree (merged, or no PR and no commit of its own) and its ignored files, from the root checkout")
    c.add_argument("id")
    c = command("scratch-rm", "delete $HOME/.cache/ID, the ticket's scratch")
    c.add_argument("id")
    c = command("norun", "nothing in this ticket can be run (orchestrator or the person)")
    c.add_argument("id")
    c.add_argument("why")
    for name, help in (
        ("hold", "stop a seat: it ships nothing until released (orchestrator or the person)"),
        ("release", "end a seat's holds (orchestrator or the person)"),
    ):
        c = command(name, help)
        c.add_argument("to", metavar="SEAT")
        c.add_argument("why")
    c = command("answer", "what you did about a mistake the second AI called out, or why it is none")
    c.add_argument("n", type=int, help="its number on the board")
    c.add_argument("text")
    c = command("wrong", "strike a mistake the second AI got wrong (orchestrator or the person)")
    c.add_argument("n", type=int, help="its number on the board")
    c.add_argument("why")
    c = command("round", "a review round that ended, and its cause (orchestrator or the person)")
    c.add_argument("id")
    c.add_argument("cause", choices=CAUSES)
    c.add_argument("text", help="one line: what the round was about")
    c = command("handoff", "a ticket's handoff, or its last one with no text; alone, the project issue's text", seat=False)
    c.add_argument("id", nargs="?")
    c.add_argument("text", nargs="?", help="its state; what's left; the next step")
    c.add_argument("--seat", dest="of", help="with no ticket, the seat whose history to print")
    c = command("left", "what stops the team from ending; exit 1 while anything does")
    mode = c.add_mutually_exclusive_group()
    mode.add_argument("--end", action="store_true", help="when nothing is left, close the board to changes")
    mode.add_argument("--resume", action="store_true", help="open a board that --end closed")
    c = command("comment", "comment on a ticket (Postgres runs)")
    c.add_argument("id")
    c.add_argument("text", help="the comment, or - to read it from stdin")
    c = command("comments", "print a ticket's comments (Postgres runs)")
    c.add_argument("id")
    c.add_argument("--json", action="store_true")
    c = command(
        "outcome",
        "record a ticket's merged PR, read from GitHub (orchestrator or the person); a ticket no seat took has no outcome",
    )
    c.add_argument("id")
    c.add_argument("--pr", type=int)
    c.add_argument(
        "--followup-of", help="the ticket whose leftover review findings this fixed"
    )
    c.add_argument(
        "--repo", help="OWNER/NAME (default: the repo of the ticket's worktree)"
    )
    c = command(
        "regression", "record that merged or finished work broke something; opens an audit ticket"
    )
    c.add_argument("id")
    c.add_argument("evidence", help="what broke and where it shows")
    c = command(
        "backfill", "record the outcome of every put-back ticket whose PR merged"
    )
    c.add_argument(
        "--repo", help="OWNER/NAME (default: the repo of each ticket's worktree)"
    )
    c = command(
        "grade",
        "what a put-back ticket was worth, in your own words; or points off or back, with why "
        "(orchestrator or the person)",
    )
    c.add_argument("id")
    c.add_argument("note", help="what happened; with --deduct or --give-back, why")
    c.add_argument("--part", action="append", default=[], metavar="'PART: LETTER, WHY'",
                   help="one part the work touched, such as its speed or the phone layout, with its letter; once for each")
    c.add_argument("--plan", metavar="'LETTER, WHY'", help="what the plan was worth, apart from what was built from it")
    c.add_argument("--work", help="the type of work: one `board work` lists, or a new one with --means")
    c.add_argument("--means", help="what a new type of work covers, in one line")
    c.add_argument("--difficulty", help="how hard it was, and why")
    c.add_argument("--strengths", help='what the seat did well; "none" is an answer')
    c.add_argument("--weaknesses", help='what it did badly; "none" is an answer')
    points = c.add_mutually_exclusive_group()
    points.add_argument("--deduct", metavar="CODE|POINTS", help=f"a number of points, or one of: {', '.join(DEDUCTIONS)}")
    points.add_argument("--give-back", metavar="POINTS", type=float, help="return points the count took off")
    c.add_argument(
        "--for", dest="for_seat", help="the seat graded (default: the ticket's last holder)"
    )
    c = command("finding", "a valid review finding and the defect class the model named")
    c.add_argument("id")
    c.add_argument("defect", nargs="?", help="a number from the list, or the class in a few words")
    c.add_argument("--new", metavar="WHY", help="a class not on the list: why it is different")
    c = command("ruling", "the orchestrator's ruling on a ticket")
    c.add_argument("id")
    c.add_argument("kind", choices=["redesign"])
    c.add_argument("text", help="what changes")
    c = command("reassign", "move a ticket (chief only, F except for a pre-work rung correction)")
    c.add_argument("id")
    c.add_argument("to", metavar="SEAT")
    c.add_argument("why")
    c.add_argument(
        "--outside-merged",
        action="store_true",
        help="the outside PRs an open ticket needs are merged (you checked)",
    )
    c = command("size", "a ticket's changed lines against team.toml's max_pr_lines")
    c.add_argument("id")
    c.add_argument("--base")
    c.add_argument("--lines", type=int, help="check a planned count instead (Stop 1)")
    c = command("ready", "the facts a ready claim rests on, read from GitHub")
    c.add_argument("pr", type=int)
    c.add_argument("--repo", help="OWNER/NAME (default: the repo of the ticket's worktree)")
    c.add_argument(
        "--without",
        action="append",
        default=[],
        metavar="BOT",
        help="skip this review bot by login, even before it posts (repeatable)",
    )
    for name, help in (
        ("show", "print the board, or with ID one ticket: its row, notes and handoff"),
        ("cards", "print the report cards"),
    ):
        c = command(name, help)
        if name == "show":
            c.add_argument("id", nargs="?")
        c.add_argument("--json", action="store_true")
    c = command("models", "every lane's grades by model, or with MODEL the entries behind one")
    c.add_argument("model", nargs="?")
    c.add_argument("--good-at", help="what it is good at, for every lane (orchestrator or the person)")
    c.add_argument("--bad-at", help="what it is bad at, for every lane (orchestrator or the person)")
    c.add_argument("--json", action="store_true")
    c = command("work", "the types of work every lane grades under, or with WORK who did it and how it went")
    c.add_argument("work", nargs="?")
    c.add_argument("--into", metavar="TYPE", help="the type WORK is another name for (orchestrator or the person)")
    command("render", "rebuild board.md and board.html")
    c = command(
        "recover", "worktrees with unfinished work, and the session that was in each"
    )
    c.add_argument("--repo", required=True)
    c.add_argument("--since", help="YYYY-MM-DD")
    c.add_argument("--base")
    c.add_argument("--projects", default="~/.claude/projects")
    c.add_argument("--json", action="store_true")
    c.add_argument(
        "--add",
        action="store_true",
        help="put a take-over ticket on the board for each",
    )
    return p


HANDLERS = {
    "add": cmd_add,
    "import-epic": cmd_import_epic,
    "take": cmd_take,
    "note": cmd_note,
    "put": cmd_put,
    "drop": cmd_drop,
    "block": cmd_block,
    "done": cmd_done,
    "reopen": cmd_reopen,
    "ran": cmd_ran,
    "norun": cmd_norun,
    "hold": cmd_hold,
    "release": cmd_release,
    "answer": cmd_answer,
    "wrong": cmd_wrong,
    "round": cmd_round,
    "handoff": cmd_handoff,
    "left": cmd_left,
    "outcome": cmd_outcome,
    "regression": cmd_regression,
    "backfill": cmd_backfill,
    "grade": cmd_grade,
    "finding": cmd_finding,
    "ruling": cmd_ruling,
    "reassign": cmd_reassign,
    "size": cmd_size,
    "ready": cmd_ready,
    "bg": cmd_bg,
    "scratch-rm": cmd_scratch_rm,
    "worktree-rm": cmd_worktree_rm,
    "comment": cmd_comment,
    "comments": cmd_comments,
    "show": cmd_show,
    "cards": cmd_cards,
    "models": cmd_models,
    "work": cmd_work,
    "render": cmd_render,
    "watch": cmd_watch,
}


def main(argv: list[str] | None = None) -> int:
    args, rest = build_parser().parse_known_args(argv)
    if rest:
        args.verb.error(f"unrecognized arguments: {' '.join(rest)}")
    if args.cmd in ("ran", "bg"):
        args.command, found = own_flags(args.command, args.run or os.environ.get("TEAM_RUN"), args.seat or os.environ.get("TEAM_SEAT"))
        args.run, args.seat = args.run or found.get("run"), args.seat or found.get("seat")
        args.bg = getattr(args, "bg", False) or "bg" in found
    run_s = args.run or os.environ.get("TEAM_RUN")
    run = Path(run_s).expanduser().resolve() if run_s else None
    try:
        if args.cmd == "recover":
            return cmd_recover(run, args)
        if run is None:
            raise BoardError("which run? pass --run RUN_DIR or set TEAM_RUN")
        return HANDLERS[args.cmd](run, args)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    except (BoardError, pg.PgError) as e:
        print(f"board: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
