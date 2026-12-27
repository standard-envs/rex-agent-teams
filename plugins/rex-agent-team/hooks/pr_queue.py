#!/usr/bin/env python3
"""pr_queue: the run's watcher of a repo's PR queue, and the ping that tells the orchestrator.

  pr_queue.py --run RUN_DIR [--repo OWNER/NAME] [--once]

Every minute, and at once when a board change on a PR or the run's start nudges it (wake.py; where its pipe
cannot be made it says so and reads each minute only), it reads the repo's open PRs from GitHub in one query.
The repo is --repo, else $TEAM_REPO (OWNER/NAME), else the repo the run was started in. A ticket's unmerged PR
that is not there is then asked for by number in each other repo a remote of its worktree names. No model runs,
and nothing is decided by one:

  1. A PR of the repo's own people (owner, member or collaborator: anyone can open one on a public repo,
     and what reaches the orchestrator instructs it) is clear when GitHub is done with its head: it
     conflicts with its base, or a check failed, or every check has finished and every review bot has
     reviewed the head. A slow bot gives a `reviewing` row after ROUND and a `stalled` row after STALL.
     Both can suggest skipping a review bot. A repo with no checks holds it up for NO_CHECKS. A PR
     with nothing left on it whose base branch has since changed files it changes too is a `stale` row, which
     says to rebase: its tests ran on the older base. Each clear PR is written to the board's "Clear on
     GitHub" column as a `clear` row: the PR, its head, its state, its open threads, what is left on it,
     and the time. A new row whenever one of the head, the state or the open threads is not the PR's
     last row's, so a push, threads answered or opened again, or a new thread clears it again. A PR on no
     ticket of the run is looked at in every tenth read only (OTHERS), to spare the account's GitHub quota.
  2. The ping: each PR's newest `clear` row the orchestrator has not been told, of a PR on one of the
     run's tickets, goes to it in one message, with each open thread's id and what the reviewers wrote on it, and what a
     review bot wrote only in the text of its review of that head (board.review_points), and a `pinged` row with
     the same key is written once the message has gone. One that does not go is sent at the next read. A PR on no ticket of the run is on the board page only, and one whose
     ticket waits on the user is told once per head, in an earlier run of a carried board too. A row
     whose PR has closed, or has a newer head, is a state already past and is not told. Nothing is sent
     (a red default branch included) until anyone but the run's own scripts has written to this run
     (board.orchestrator_started: the orchestrator's first message from its person, a seat's or the
     person's event, a comment); the rows are written to the board page all the same.

A read GitHub refuses is asked again at the next minute; after OUTAGE_FAILS consecutive failures for a repo it
records `github_down` and alerts the orchestrator once started, and records `github_up` when reads answer again. One
per run; each launcher starts it, and it ends when the run's workspace is another run's.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import board
import minder
import pg
import team
import wake

EVERY = 60  # seconds between reads
OTHERS = 10  # a PR on no ticket is read every this many reads: 123 of 157 were, and used up the GitHub quota (2026-12-22)
NO_CHECKS = 300  # seconds after a push before "no checks" means the repo has none
COMPARE_FILES = 300  # GitHub's own limit: a comparison lists at most this many changed files
COMPARED = ("clean", "stale")  # the states a comparison of the base decided
STALL = 3600  # a review bot never got a runner: 9 h 40 m unnoticed (2026-12-15)
OUTAGE_FAILS = 3  # consecutive GitHub read failures before alerting: HTTP 403 egress block stalled 4 h 46 m (2026-12-27)
TRUNK = " defaultBranchRef { name target { oid ... on Commit { statusCheckRollup { state } } } }"
PR = (
    " number state headRefName headRefOid baseRefName baseRefOid mergeable mergeStateStatus authorAssociation author { __typename }"
    " reviewThreads(last: 100) { totalCount nodes { id isResolved } }"
    " commits(last: 1) { nodes { commit { committedDate checkSuites(first: 1) { nodes { createdAt } } status { contexts { createdAt } } statusCheckRollup { state } } } }"
)
QUEUE = (  # one line: gh passes it as a field
    "query($owner: String!, $name: String!, $after: String) { repository(owner: $owner, name: $name) {" + TRUNK
    + " pullRequests(states: OPEN, first: 50, after: $after) { pageInfo { hasNextPage endCursor } nodes {" + PR + " } } } }"
)  # fmt: skip
ONE = (
    "query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) {" + TRUNK
    + " pullRequest(number: $number) {" + PR + " } } }"
)  # fmt: skip


def slug(cwd: str | None) -> str | None:
    """OWNER/NAME of the repo a folder is in (its URL can hold a login), or None."""
    url = board.git(cwd, "remote", "get-url", "origin") if cwd else None
    return "/".join(re.split("[:/]", url.removesuffix(".git"))[-2:]) if url else None


def repo_of(run: Path, given: str | None) -> str:
    """--repo, else $TEAM_REPO, else OWNER/NAME of the folder the run was started in."""
    if given or os.environ.get("TEAM_REPO"):
        repo = str(given or os.environ["TEAM_REPO"])
        if not board.REPO.match(repo):
            raise board.BoardError(f"{repo!r} is not OWNER/NAME")
        return repo
    repo = slug(str(board.roster_file(run).get("dir") or ""))
    if not repo:
        raise board.BoardError("no repo to watch: pass --repo or set TEAM_REPO=OWNER/NAME")
    return repo


def own(tickets: Any, pr: dict[str, Any]) -> list[dict[str, Any]]:
    """The tickets open PR `pr` can be of. Its number says so where a ticket's worktree names one repo. A fork and its
    upstream can each have an open PR of that number, so where it names more, the worktree is also on the PR's
    branch, or a branch of its repo has the PR's head commit. A branch of that name is not enough: a stranger's PR
    is often from their `main`."""

    def its(t: dict[str, Any]) -> bool:
        if len(board.repos_of(t)) < 2:
            return True
        cwd = str(board.workdir(t))
        if board.git(cwd, "branch", "--show-current") == pr["headRefName"]:
            return True
        return bool(board.git(cwd, "for-each-ref", "--contains", pr["headRefOid"], "refs/heads"))

    return [t for t in tickets if str(t["pr"]) == str(pr["number"]) and its(t)]


def elsewhere(run: Path, first: str, seen: list[dict[str, Any]]) -> dict[str, list[int]]:
    """The other repos to ask, each with the PR numbers to ask it for: every repo a remote of a ticket's worktree
    names, as a fork's PR is in the fork or in its upstream and the worktree does not say which. A ticket whose
    worktree names the `first` repo too is left out when its PR is among the open ones `seen` there."""
    out: dict[str, set[int]] = {}  # two tickets can share a PR
    for t in board.fold(ours(run)[0]).values():
        named = board.repos_of(t) if board.unmerged(t) else frozenset()
        if first.lower() in named and any(own([t], pr) for pr in seen):
            continue
        for repo in sorted(named - {first.lower()}):
            out.setdefault(repo, set()).add(int(t["pr"]))
    return {repo: sorted(numbers) for repo, numbers in out.items()}


def one(number: int) -> dict[str, Any]:
    """$GH_REPO with its PR `number`, as `queue` reads them; {} when it has no such open PR."""
    try:
        got = (board.gh_graphql({"number": number}, None, None, ONE).get("data") or {}).get("repository") or {}
    except board.BoardError as e:
        if "Could not resolve to a PullRequest" in str(e):  # it is in another repo the worktree names
            return {}
        raise
    return got if (got.get("pullRequest") or {}).get("state") == "OPEN" else {}


def queue(only: list[int] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The default branch and every open PR of $GH_REPO, each with its open threads' ids. With `only`, its open PRs
    of these numbers and nothing else: every open PR of a big upstream took 140 s to read (2026-12-23)."""
    prs: list[dict[str, Any]] = []
    after: dict[str, str] = {}
    got: dict[str, Any] = {}
    for number in only or []:
        if its := one(number):
            got = its
            prs.append(its["pullRequest"])
    while only is None:
        got = (board.gh_graphql(after, None, None, QUEUE).get("data") or {}).get("repository") or {}
        page = got.get("pullRequests") or {}
        prs += page.get("nodes") or []
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        after = {"after": info["endCursor"]}
    for pr in prs:  # a stranger's PR is not watched, so its threads are not read past the first page
        t = pr["reviewThreads"]
        pr["open"] = sorted(
            board.open_threads(pr["number"], None) if t["totalCount"] > 100 and minder.insider(pr) else [n["id"] for n in t["nodes"] if not n["isResolved"]]
        )  # fmt: skip
    return got.get("defaultBranchRef") or {}, prs


def pushed_at(commit: dict[str, Any]) -> str:
    """When the commit reached GitHub: the first check suite or commit status made at it, which follow the push
    (a repo may report only statuses); else, in a repo with neither, its commit date, which is older when a seat
    committed long before it pushed."""
    made = [s["createdAt"] for s in (commit.get("checkSuites") or {}).get("nodes") or [] if s]
    made += [c["createdAt"] for c in (commit.get("status") or {}).get("contexts") or []]
    return max(made, key=minder.since) if made else commit["committedDate"]  # the longest ago


def review_delay(pr: dict[str, Any], going: list[str], pushed: float, *, blocked: bool = False) -> tuple[str, str]:
    """Name slow reviews and distinguish them from checks still blocking the merge."""
    bots = sorted({bot for reason in going if (bot := board.pending_bot(reason))})
    stalled = pushed >= STALL
    who = "; ".join(going) + ("," if stalled else "")
    if not stalled and bots and board.UNLISTED not in going:
        who = f"{', '.join(bots)} still reviewing"
    if blocked:
        fix = "if a required check is stuck, re-run that check"
    elif board.UNLISTED in going:
        fix = "check the incomplete list on GitHub"
    elif bots:
        fix = (
            "if no bot finished, review the whole diff yourself. Once required checks pass and threads are resolved,"
            f" run `board ready {pr['number']} --without <bot>` now for the slow review bot"
        )
    else:
        fix = "review the whole diff yourself and check which bots commented on the PR"
    return ("stalled" if stalled else "reviewing"), f"{who} {int(pushed // 60)}m after the push: {fix}"


def compare(base: str, head: str) -> dict[str, Any]:
    """GitHub's comparison of two commits or branches of $GH_REPO: the commits `head` has that `base` lacks
    (`ahead_by`), the files they change, and the commit both start from."""
    argv = ["gh", "api", f"repos/{{owner}}/{{repo}}/compare/{base}...{head}"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=60)
        got = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        got = None
    if not isinstance(got, dict):
        raise board.BoardError(f"gh could not compare {base}...{head}")
    return got


def overlap(pr: dict[str, Any]) -> list[str] | None:
    """The files the PR changes that its base branch has also changed since the PR branched from it: tests that
    passed on the older base say nothing about the merge. Markdown is left out: no test runs it, and nearly every
    PR adds a CHANGELOG line, so it alone would send every PR behind its base back for a rebase and a new review
    round. Empty when a read fails, so a failed read never holds a PR up; None when a side's list is full
    (COMPARE_FILES), so the files it left out may overlap. The base is compared at the tip the queue read
    (`baseRefOid`), set as `compared` once GitHub answered, so only an answer is kept and a failed read is
    asked again next minute."""
    base = pr.get("baseRefOid") or pr.get("baseRefName")
    if not base:
        return []
    try:
        theirs = compare(pr["headRefOid"], base)
        if theirs.get("ahead_by"):
            ours = compare(theirs["merge_base_commit"]["sha"], pr["headRefOid"])
    except (board.BoardError, KeyError, TypeError):
        return []
    pr["compared"] = pr.get("baseRefOid")
    if not theirs.get("ahead_by"):
        return []
    if any(len(c.get("files") or []) >= COMPARE_FILES for c in (ours, theirs)):
        return None

    def paths(compared: dict[str, Any]) -> set[str]:  # a renamed file is the same file under either name
        return {p for f in compared.get("files") or [] for p in (f["filename"], f.get("previous_filename")) if p}

    return sorted(p for p in paths(ours) & paths(theirs) if not p.endswith(".md"))


def clear(pr: dict[str, Any], was: dict[str, Any] | None = None) -> tuple[str, str] | None:
    """(state, what is left) once GitHub is done with the PR's head; None while it is not. `was` is the PR's
    newest row: its comparison stands while neither the head nor the base tip has moved since."""
    if pr["mergeable"] == "CONFLICTING":
        return "conflict", "it conflicts with its base: rebase it and push"
    tips = pr["commits"]["nodes"]
    checks = board.blocking(pr, tips[0]["commit"]) if tips else "none"
    pushed = minder.since(pushed_at(tips[0]["commit"])) if tips else NO_CHECKS
    if checks in minder.RED:
        return "failed", f"a check failed: `gh pr checks {pr['number']}` names it"
    if checks in ("PENDING", "EXPECTED") or (checks == "none" and pushed < NO_CHECKS):
        if pushed < STALL:
            return None
        going = [w for w in minder.unfinished(pr["number"], None) if w != board.NO_REVIEWER]
        return review_delay(pr, going, pushed, blocked=True) if going else None
    if pr["mergeable"] == "UNKNOWN":
        return None
    going = minder.unfinished(pr["number"], None)
    if going:
        return review_delay(pr, going, pushed) if pushed >= minder.ROUND else None
    if pushed < minder.ROUND:
        pr["open"] = sorted(board.open_threads(pr["number"], None))  # read after the bots were seen done
    if pr["open"]:
        return "threads", f"{board.plural(len(pr['open']), 'review thread')} open: fix every valid one in one push"
    was = was or {}
    if was.get("state") in COMPARED and was.get("base") and (was["head"], was["base"]) == (pr["headRefOid"], pr.get("baseRefOid")):
        pr["compared"] = was["base"]
        return was["state"], was.get("text", "")  # GitHub is not asked again each minute for the same two tips
    both = overlap(pr)
    if both is None:
        return "stale", (
            f"GitHub lists only {COMPARE_FILES} files of a comparison, so whether {pr['baseRefName']} has changed"
            f" files this PR changes is unknown: rebase onto {pr['baseRefName']}, run the tests and push"
        )
    if both:
        return "stale", (
            f"{pr['baseRefName']} has changed {', '.join(both)} since this branch left it, which this PR"
            f" changes too: rebase onto {pr['baseRefName']}, run the tests and push"
        )
    return "clean", f"no open threads and checks done: run `board ready {pr['number']}`"


def ours(run: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every event of the run's store (tickets carried from an earlier run are in it), and this run's."""
    run_id = board.store.store_for(run).run_id
    every = board.read_events(run)[0]
    return every, [e for e in every if board.ours(e, run_id)]


def record(run: Path, ref: dict[str, Any], prs: list[dict[str, Any]], others: bool = True) -> None:
    """Step 1: write a row for each PR GitHub is done with, unless its last row says the same. Without
    `others`, GitHub is asked nothing about a PR on none of the run's tickets."""
    every, mine = ours(run)
    tickets = board.fold(every).values()
    if board.orchestrator_started(run, every):  # a red trunk is told once the run has started
        minder.trunk(run, os.environ["GH_REPO"], ref, mine)
    here = os.environ["GH_REPO"].lower()  # PR numbers repeat across repos, and a run can move
    last = {e["pr"]: e for e in mine if e["op"] == "clear" and e.get("repo") == here}  # each PR's newest row
    for pr in prs:  # a stranger's PR is not watched
        was = last.get(pr["number"]) or {}
        got = clear(pr, was) if minder.insider(pr) and (others or ticket(run, own(tickets, pr), pr["number"])) else None
        if not got:
            continue
        base = pr.get("compared")  # the base tip GitHub answered for; none when the read failed
        same = (was.get("head"), was.get("state"), was.get("open", [])) == (pr["headRefOid"], got[0], pr["open"])
        if same and base in (None, was.get("base")):  # a failed read changes nothing, and is asked again next minute
            continue
        e = board.event(
            "pr-queue", "clear", board.NO_TICKET, pr=pr["number"], head=pr["headRefOid"], state=got[0],
            open=pr["open"], base=base, text=f"PR {pr['number']}: {got[1]}",
            key=was["key"] if same and was.get("key") else uuid.uuid4().hex,  # only the base moved: told once already
            repo=here,
        )  # fmt: skip
        board.change(run, lambda _, e=e: [e])


def lead(run: Path) -> str:
    """The roster's orchestrator tab, read as `team send` reads the roster: a lineup may name it otherwise."""
    try:
        agents = team.run_roster(run).agents
    except (team.TeamError, OSError):
        return "orchestrator"
    return next((a.tab for a in agents if a.role == "orchestrator"), "orchestrator")


def ticket(run: Path, tickets: Any, number: int) -> dict[str, Any] | None:
    """The run's ticket on PR `number` of the watched repo: a ticket in another repo with that number is not it."""
    return board.watched_ticket(tickets, number, os.environ["GH_REPO"], str(board.roster_file(run).get("dir") or ""))


def ping(run: Path, prs: list[dict[str, Any]], second: bool = False) -> None:
    """Step 2: tell the orchestrator each PR's newest clear row it has not been told, of a PR on one
    of the run's tickets. Any other PR is on the board page only: it is not the run's work. Its row is read
    again each minute, so it is told once a ticket names that PR. `second`: $GH_REPO is not the run's first
    repo, so the message names it."""
    every, mine = ours(run)
    if not board.orchestrator_started(run, every):  # its rows wait until the run has started
        return
    told = {e.get("key") for e in every if e["op"] == "pinged"}  # a key is one row's, in whichever run it was told
    tickets = board.fold(every).values()
    here = os.environ["GH_REPO"].lower()  # a row of another repo waits until that repo is watched again
    rows = [e for e in mine if e["op"] == "clear" and e.get("repo") == here]
    # each PR and head it was told of, in an earlier run of a carried board too: a parked PR is not told again there
    heads = {(e["pr"], e["head"]) for e in every if e["op"] == "clear" and e.get("repo") == here and e.get("key") in told}
    latest = {e["pr"]: e for e in rows}  # an older row untold is a state already past: only the newest is news
    for e in [e for e in latest.values() if e.get("key") not in told]:
        now = next((p for p in prs if p["number"] == e["pr"]), None)
        if not now or now["headRefOid"] != e["head"]:  # closed or merged, or pushed since: its row is a state already past
            continue
        t = ticket(run, own(tickets, now), e["pr"])
        if not t:
            continue
        # One ping per head while its ticket waits on the user: one parked PR's rows flapped between a failed
        # check and `board ready` at one head, 23 pings (2026-12-13). The rows stay on the board page.
        if t.get("state") == "waiting" and (e["pr"], e["head"]) in heads:
            continue
        who = t["seat"] or t["owner"]
        whose = f"{t['id']}, {who}'s" if who else f"{t['id']}, no seat on it"
        if t.get("state") in ("waiting", "blocked"):  # a merge may be the user's to answer first
            why = next((b.get("text") or "" for b in reversed(every) if b["op"] == "block" and b.get("id") == t["id"]), "")
            on = "waiting on the user" if t["state"] == "waiting" else "blocked"
            whose += f", {on}: {' '.join(why.split())}"
        text = f"Clear on GitHub at {e['head'][:10]} ({board.local(e['ts'])}): {e['text']} ({whose})."
        if second:
            text += f" It is in {os.environ['GH_REPO']}: pass `--repo {os.environ['GH_REPO']}` to `gh` and `board ready`."
        said = [f"thread {i}\n{minder.words(i, None)}" for i in e.get("open") or [] if i in now["open"]]
        # What a bot put only in its review's text has no thread to name. These states come once every review is done.
        if e["state"] in ("threads", *COMPARED):
            points = board.review_points(board.whole_pr(e["pr"], None, None)[1], e["head"])
            said += [f"no thread, in {p['bot']}'s review\n{p['text']}\n{p['url']}" for p in points]
        full = "\n\n".join([text, *said, *(["Check each against the code before it is acted on."] if said else [])])
        if minder.send(run, lead(run), full, by="pr-queue"):
            done = board.event("pr-queue", "pinged", board.NO_TICKET, pr=e["pr"], key=e["key"], text=text)
            board.change(run, lambda _, done=done: [done])
            heads.add((e["pr"], e["head"]))


def github_down(run: Path, repo: str, error: Exception) -> None:
    """Record `github_down` once per outage for `repo` and alert the lead once started."""
    key = repo.lower()
    every, mine = ours(run)
    state = [e for e in mine if e["op"] in ("github_down", "github_up") and e.get("repo") == key]
    latest = state[-1] if state else None
    started = board.orchestrator_started(run, every)
    why = board.secrets_hidden.hide(f"GitHub reads keep failing for {repo}: {' '.join(str(error).split())}")
    alert = f"{why}. Check GitHub egress, open an ASK-* block for affected merges, and keep seats on local work or wind down."
    if latest and latest["op"] == "github_down":
        told = {e.get("key") for e in mine if e["op"] == "pinged"}
        if started and not latest.get("told") and latest.get("key") not in told:
            if minder.send(run, lead(run), alert, by="pr-queue"):
                e = board.event("pr-queue", "pinged", board.NO_TICKET, key=latest["key"], repo=key, text=why)
                board.change(run, lambda _, e=e: [e])
        return
    if started:
        if not minder.send(run, lead(run), alert, by="pr-queue"):
            return
        e = board.event("pr-queue", "github_down", board.NO_TICKET, repo=key, told=True, text=why)
    else:
        e = board.event("pr-queue", "github_down", board.NO_TICKET, repo=key, key=uuid.uuid4().hex, text=why)
    board.change(run, lambda _, e=e: [e])


def github_up(run: Path, repo: str) -> None:
    """Record `github_up` when `repo` answers again after `github_down`, and tell the lead if started."""
    key = repo.lower()
    every, mine = ours(run)
    state = [e for e in mine if e["op"] in ("github_down", "github_up") and e.get("repo") == key]
    if not state or state[-1]["op"] != "github_down":
        return
    text = f"GitHub reads answer again for {repo}"
    e = board.event("pr-queue", "github_up", board.NO_TICKET, repo=key, text=text)
    board.change(run, lambda _, e=e: [e])
    if board.orchestrator_started(run, every):
        minder.send(run, lead(run), f"{text}.", by="pr-queue")


@contextlib.contextmanager
def asked_again(run: Path | None = None, repo: str | None = None, fails: dict[str, int] | None = None) -> Iterator[None]:
    """Say what a read failed on, and carry on: it is asked again at the next read."""
    try:
        yield
    except (board.BoardError, OSError) as e:
        minder.complain(board.secrets_hidden.hide(f"pr_queue: {e}"))
        if run is not None and repo and fails is not None:
            key = repo.lower()
            fails[key] = fails.get(key, 0) + 1
            if fails[key] >= OUTAGE_FAILS:
                with asked_again():
                    github_down(run, repo, e)
    except (board.Refused, pg.PgError) as e:
        minder.complain(board.secrets_hidden.hide(f"pr_queue: {e}"))
    except (AttributeError, LookupError, TypeError) as e:  # a null in GitHub's reply ended it for 50m (2026-12-22)
        minder.complain(board.secrets_hidden.hide(f"pr_queue: a reply was not in its usual shape: {e!r}"))
    else:
        if run is not None and repo and fails is not None:
            fails[repo.lower()] = 0
            with asked_again():
                github_up(run, repo)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pr_queue.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", required=True)
    p.add_argument("--repo", help="OWNER/NAME (default: $TEAM_REPO, else the run's repo)")
    p.add_argument("--once", action="store_true", help="read once and stop")
    args = p.parse_args(argv)
    run = Path(args.run).expanduser().resolve()
    if not run.is_dir():
        print(f"pr_queue: run folder {run} is missing", file=sys.stderr)
        return 2
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "pr_queue.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(f"{run.name}: its PR queue is already watched")
            return 0
        try:
            rfd, wfd = wake.open_fifo(run, "pr_queue")
        except OSError as e:  # no pipe can be made here: it reads each minute, as it did before there was one
            minder.complain(f"pr_queue: no wake pipe, reading every {EVERY}s: {e}")
            rfd = wfd = None
        reads = 0
        fails: dict[str, int] = {}
        try:
            while run.is_dir():
                if rfd is not None:
                    wake.drain(rfd)  # what was nudged before this read is in it; a nudge during it wakes the wait below
                first, seen, others = "", [], {}
                ended = board.ended_marker(run).exists()
                with asked_again():
                    if board.live_reading(run)[1]:
                        break
                    if not ended:
                        first = os.environ["GH_REPO"] = repo_of(run, args.repo)  # each read: a routing refresh can move the run
                if not ended and first:
                    with asked_again(run, first, fails):
                        ref, prs = queue()
                        seen = prs
                        reads += 1  # before the read: one bad PR on no ticket must not make every read a full one
                        record(run, ref, prs, reads % OTHERS == 1)
                        ping(run, prs)
                if not ended:
                    with asked_again():
                        others = elsewhere(run, first, seen) if first else {}
                    for repo, numbers in others.items():
                        with asked_again(run, repo, fails):  # one repo GitHub refuses does not stop the others
                            os.environ["GH_REPO"] = repo
                            ref, prs = queue(numbers)
                            record(run, ref, prs, False)
                            ping(run, prs, True)
                if args.once:
                    break
                if rfd is None:
                    time.sleep(EVERY)
                else:
                    wake.wait(rfd, EVERY)  # a board change on a PR or the run's start wakes it at once
        finally:
            if rfd is not None:
                wake.close_fifo(rfd, wfd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
