"""pr_queue's rows: a new one whenever a PR's head, state or open threads change, none when nothing did."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
for folder in ("scripts", "hooks"):
    sys.path.insert(0, str(PLUGIN / folder))

import pr_queue
import wake
from test_rex import B, env, listed  # noqa: F401  (env is a fixture)


@pytest.fixture(autouse=True)
def reviews(monkeypatch):
    """The reviews a ping reads: (commit, text) of each, by one bot, none unless a test adds some."""
    left: list[tuple[str, str]] = []

    def whole_pr(number, cwd, repo):
        nodes = [{"author": {"login": "review-bot", "__typename": "Bot"}, "commit": {"oid": oid}, "body": body,
                  "url": f"https://x/pull/{number}#{i}"} for i, (oid, body) in enumerate(left)]  # fmt: skip
        return {}, {"number": number, "reviews": {"nodes": nodes}}, {}

    monkeypatch.setattr(pr_queue.board, "whole_pr", whole_pr)
    return left


def started(log):
    """The orchestrator's first message from its person, recorded as hooks/team_prompt.py does."""
    log.append(pr_queue.board.event("orchestrator", "started", pr_queue.board.NO_TICKET, text="first message from its person"))


def rows(monkeypatch, tmp_path, reads):
    """The rows written by one record() per read: (head, state, open thread ids) as GitHub showed them."""
    log: list[dict] = []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: (pr["state"], "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    for head, state, open_ids in reads:
        pr = {"number": 7, "headRefOid": head, "state": state, "open": open_ids}
        pr_queue.record(tmp_path, {}, [pr])
    return [
        (e["head"], e["state"], e.get("open", [])) for e in log
    ]  # an empty field is not written


def test_a_thread_reopened_at_one_head_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("a", "clean", []), ("a", "threads", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_new_thread_at_one_head_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("a", "threads", ["t1", "t2"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_push_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("b", "threads", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_state_change_with_the_same_threads_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("a", "failed", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_read_that_changes_nothing_writes_no_row(monkeypatch, tmp_path):
    assert rows(monkeypatch, tmp_path, [("a", "threads", ["t1"])] * 2) == [
        ("a", "threads", ["t1"])
    ]


def match(monkeypatch, tickets, repos):
    """The ticket ticket() picks for PR 7 of o/r, with each folder's repo as given and the run in /home."""
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": "/home"})
    monkeypatch.setattr(
        pr_queue.board,
        "workdir",
        lambda t: t["worktree"] if t["worktree"] in repos else None,
    )
    monkeypatch.setattr(pr_queue.board, "remotes", lambda cwd: frozenset([repos[cwd]] if cwd in repos else []))
    t = pr_queue.ticket(Path("run"), tickets, 7)
    return t and t["id"]


def test_a_ticket_in_another_repo_with_the_same_pr_number_is_not_it(monkeypatch):
    tickets = [
        {"id": "A", "pr": 7, "worktree": "/a"},
        {"id": "B", "pr": 7, "worktree": "/b"},
    ]
    assert match(monkeypatch, tickets, {"/a": "o/other", "/b": "o/r"}) == "B"
    assert match(monkeypatch, tickets[:1], {"/a": "o/other"}) is None


def test_a_ticket_whose_worktree_is_gone_is_not_matched_through_the_run_folder(
    monkeypatch,
):
    assert (
        match(
            monkeypatch, [{"id": "A", "pr": 7, "worktree": "/gone"}], {"/home": "o/r"}
        )
        is None
    )


def test_a_ticket_with_no_worktree_is_matched_through_the_run_folder(monkeypatch):
    assert (
        match(monkeypatch, [{"id": "A", "pr": 7, "worktree": None}], {"/home": "o/r"})
        == "A"
    )


def test_a_ticket_in_a_fork_of_the_watched_repo_is_matched_through_its_upstream(monkeypatch, tmp_path):
    wt = tmp_path / "wt"  # the seat's worktree: its origin is a fork, the watched repo its upstream
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    for remote, repo in (("origin", "me/r"), ("upstream", "o/r")):
        subprocess.run(["git", "-C", str(wt), "remote", "add", remote, f"git@github.com:{repo}.git"], check=True)
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": str(tmp_path)})
    t = {"id": "A", "pr": 7, "worktree": str(wt)}
    assert pr_queue.ticket(Path("run"), [t], 7) is t
    monkeypatch.setenv("GH_REPO", "o/other")
    assert pr_queue.ticket(Path("run"), [t], 7) is None


def test_the_watched_repo_is_read_again_at_each_read(monkeypatch, tmp_path):
    dirs, seen, said = ["", "/a", "/b"], [], []  # the run's folder at each read, as a routing refresh moves it
    monkeypatch.delenv("TEAM_REPO", raising=False)
    monkeypatch.setenv("GH_REPO", "o/before")
    monkeypatch.setattr(pr_queue, "EVERY", 0)
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, not dirs))
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": dirs.pop(0)})
    monkeypatch.setattr(pr_queue, "slug", lambda cwd: {"/a": "o/a", "/b": "o/b"}.get(cwd))
    monkeypatch.setattr(pr_queue, "queue", lambda: seen.append(pr_queue.os.environ["GH_REPO"]) or ({}, []))
    monkeypatch.setattr(pr_queue, "record", lambda *a: None)
    monkeypatch.setattr(pr_queue, "ping", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "complain", said.append)
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert seen == ["o/a", "o/b"] and len(said) == 1 and "no repo to watch" in said[0]


def test_a_row_belongs_to_the_repo_it_was_read_in(monkeypatch, tmp_path):
    log, sent = [], []
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: ("clean", "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, number: {"id": "T1", "seat": "agent1", "owner": None})
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) and False)  # never lands
    started(log)
    pr = {"number": 7, "headRefOid": "a", "state": "OPEN", "open": []}
    monkeypatch.setenv("GH_REPO", "o/Old")
    pr_queue.record(tmp_path, {}, [pr])
    monkeypatch.setenv("GH_REPO", "o/new")  # a routing refresh moved the run
    pr_queue.record(tmp_path, {}, [pr])  # the same number, head and state in another repo is news
    pr_queue.ping(tmp_path, [pr])
    assert [e["repo"] for e in log if e["op"] == "clear"] == ["o/old", "o/new"]
    assert len(sent) == 1  # the old repo's row waits for that repo, and is not told as this one's


def test_only_a_pr_on_one_of_the_runs_tickets_is_pinged(monkeypatch, tmp_path):
    log, sent = [], []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: ("clean", "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    mine = {"id": "T1", "seat": "agent1", "owner": "agent1"}
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, number: mine if number == 7 else None)
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) or True)
    started(log)
    prs = [{"number": n, "headRefOid": "a", "state": "OPEN", "open": []} for n in (7, 8)]
    pr_queue.record(tmp_path, {}, prs)
    pr_queue.ping(tmp_path, prs)
    pr_queue.ping(tmp_path, prs)  # a minute later: still nothing for PR 8
    assert [e["pr"] for e in log if e["op"] == "clear"] == [7, 8]  # both on the board page
    assert len(sent) == 1 and "PR 7" in sent[0] and "T1, agent1's" in sent[0]
    assert [e["pr"] for e in log if e["op"] == "pinged"] == [7]


def test_a_failing_check_the_base_does_not_require_leaves_the_pr_clean(monkeypatch):
    monkeypatch.setattr(pr_queue.minder, "unfinished", lambda number, cwd: [])
    def pr(merge_state: str) -> dict:
        tip = {"committedDate": "2020-01-01T00:00:00+00:00", "statusCheckRollup": {"state": "FAILURE"}}
        return {"number": 7, "mergeable": "MERGEABLE", "mergeStateStatus": merge_state, "open": [],
                "commits": {"nodes": [{"commit": tip}]}}  # fmt: skip

    assert pr_queue.clear(pr("UNSTABLE"))[0] == "clean"  # only a security scan or a review failed
    assert pr_queue.clear(pr("BLOCKED"))[0] == "failed"


def test_a_ping_for_a_ticket_blocked_on_the_user_says_so(monkeypatch, tmp_path):
    log, sent = [], []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: ("clean", "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    waiting = {"id": "T1", "seat": None, "owner": "agent1", "state": "waiting"}
    held = {"id": "T2", "seat": "agent2", "owner": "agent2", "state": "taken"}
    blocked = {"id": "T3", "seat": None, "owner": "agent3", "state": "blocked"}
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, number: {7: waiting, 8: held, 9: blocked}[number])
    monkeypatch.setattr(pr_queue.board, "fold", lambda events: {})
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) or True)
    log.append({"op": "block", "id": "T1", "human": True, "text": "the plan adds a 30-day Delete rule on the bucket: apply it?"})
    log.append({"op": "block", "id": "T3", "text": "waits on T1's migration"})
    started(log)
    prs = [{"number": n, "headRefOid": "a", "state": "OPEN", "open": []} for n in (7, 8, 9)]
    pr_queue.record(tmp_path, {}, prs)
    pr_queue.ping(tmp_path, prs)
    assert len(sent) == 3
    assert "waiting on the user: the plan adds a 30-day Delete rule on the bucket: apply it?" in sent[0]
    assert "T2, agent2's" in sent[1] and "waiting on the user" not in sent[1]
    assert "blocked: waits on T1's migration" in sent[2] and "waiting on the user" not in sent[2]


TOLD = "Check each against the code before it is acted on."


@pytest.mark.parametrize("state", ["clean", "stale", "threads", "failed"])
def test_a_point_only_in_a_reviews_text_goes_with_the_ping_once(monkeypatch, tmp_path, reviews, state):
    log, sent, open_ids = [], [], ["t1"] if state == "threads" else []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue.minder, "words", lambda key, cwd: "a.py:3\nreview-bot: off by one")
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: (state, "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, number: {"id": "T1", "seat": "agent1", "owner": None})
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) or True)
    reviews += [
        ("old", "```\nNitpick comments:\n- a point on the commit before\n```"),
        ("a", "```\nInline comments:\n- in a thread\n\nArchitecture findings:\n- major: two owners\n\nNitpick comments:\n- name it\n```"),
    ]
    started(log)
    pr = {"number": 7, "headRefOid": "a", "state": "OPEN", "open": open_ids}
    pr_queue.record(tmp_path, {}, [pr])
    pr_queue.ping(tmp_path, [pr])
    pr_queue.ping(tmp_path, [pr])  # a minute later
    (said,) = sent
    points = ["major: two owners" in said, "- name it" in said, "https://x/pull/7#1" in said]
    assert points == [state != "failed"] * 3 and said.count(TOLD) == (state != "failed")
    assert "in a thread" not in said and "the commit before" not in said
    assert ("off by one" in said) == (state == "threads")


def test_a_secret_in_a_reviews_text_is_masked_in_the_message(monkeypatch, env, reviews):
    """Through the real minder.send and `team send`, which writes a message of many lines to a file."""
    log, run = [], env.run
    monkeypatch.setenv("TEAM_PAUSE", "0")
    monkeypatch.setenv("TEAM_VERIFY_WAIT", "0")
    listed(env, "starts", B["orch"])
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, number: {"id": "T1", "seat": "agent1", "owner": None})
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    key = f"ghp_{'a1' * 18}"
    reviews.append(("a", f"```\nArchitecture findings:\n- major: the log holds {key}\n```"))
    started(log)
    log.append(pr_queue.board.event("pr-queue", "clear", pr_queue.board.NO_TICKET, pr=7, head="a", state="clean", key="k", repo="o/r", text="PR 7: left"))
    pr_queue.ping(run, [{"number": 7, "headRefOid": "a", "state": "OPEN", "open": []}])
    (message,) = (run / "msgs").iterdir()
    assert "- major: the log holds [secret hidden]" in message.read_text()
    assert not [p for p in run.rglob("*") if p.is_file() and key in p.read_text()] and log[-1]["op"] == "pinged"


def reviewer(
    monkeypatch, status: str | None, pushed_ago: int = 1800, rollup: str = "SUCCESS", merge: str = "CLEAN", committed_ago: int | None = None,
    name: str = "review", statused: bool = False,
) -> tuple[str, str] | None:
    """clear() of a PR pushed `pushed_ago` seconds ago (its first check suite; committed `committed_ago` seconds
    ago, the same when None) whose github-actions run `name` is at `status`, read as `board ready` reads it; a None `status` is a run GitHub lists as null."""
    head = "h1"
    run = {"name": name, "status": status, "conclusion": "SUCCESS" if status == "COMPLETED" else None}
    full = {
        "number": 7, "headRefOid": head, "reviews": {"nodes": [
            {"author": {"__typename": "Bot", "login": "github-actions"}, "commit": {"oid": head}}]},
        "comments": {"nodes": []},
        "checkSuites": {"nodes": [{"app": {"slug": "github-actions"}, "checkRuns": {"nodes": [run if status else None]},
                                   "matchingPullRequests": {"nodes": [{"number": 7}]}}]},
    }  # fmt: skip
    monkeypatch.setattr(pr_queue.board, "whole_pr", lambda number, cwd, repo: ({}, full, None))
    monkeypatch.setattr(pr_queue.board, "commit_suites", lambda oid, cwd, repo: [])
    ago = lambda s: (datetime.now(UTC) - timedelta(seconds=s)).isoformat()  # noqa: E731
    tip = {"committedDate": ago(pushed_ago if committed_ago is None else committed_ago), "statusCheckRollup": {"state": rollup}}
    if committed_ago is not None:  # pushed when its first check suite, or with `statused` its first status, was made
        made = {"nodes": [{"createdAt": ago(pushed_ago)}]} if not statused else {"contexts": [{"createdAt": ago(pushed_ago)}]}
        tip["status" if statused else "checkSuites"] = made
    pr = {"number": 7, "mergeable": "MERGEABLE", "mergeStateStatus": merge, "open": [], "commits": {"nodes": [{"commit": tip}]}}
    return pr_queue.clear(pr)


def test_a_review_still_running_long_after_the_push_is_reviewing_not_clean(monkeypatch):
    state, text = reviewer(monkeypatch, "IN_PROGRESS")
    assert state == "reviewing" and "github-actions still reviewing" in text
    assert "`board ready 7 --without <bot>`" in text and "review the whole diff" in text
    assert "nothing to do yet" not in text


def test_a_check_run_github_lists_as_null_is_waited_for_and_names_no_bot(monkeypatch):
    state, text = reviewer(monkeypatch, None)
    assert state == "reviewing" and text.startswith("GitHub has not finished listing the checks 30m after the push")
    assert "--without" not in text


def test_a_review_still_running_an_hour_after_the_push_is_stalled(monkeypatch):
    state, text = reviewer(monkeypatch, "IN_PROGRESS", pushed_ago=pr_queue.STALL + 60)
    assert state == "stalled" and "github-actions review is in_progress, 61m after the push" in text
    assert "`board ready 7 --without <bot>`" in text and "review the whole diff" in text
    assert "re-request" not in text and "ask the user" not in text


def test_a_required_review_check_stuck_queued_is_stalled(monkeypatch):
    """A queued review check the base requires keeps the rollup PENDING and the PR BLOCKED."""
    assert reviewer(monkeypatch, "QUEUED", rollup="PENDING", merge="BLOCKED") is None
    state, text = reviewer(monkeypatch, "QUEUED", pushed_ago=pr_queue.STALL + 60, rollup="PENDING", merge="BLOCKED")
    assert state == "stalled" and "github-actions review is queued, 61m after the push" in text
    assert "re-run that check" in text and "--without" not in text


def test_a_build_stuck_an_hour_is_named_as_the_build_not_a_review(monkeypatch):
    """CI and review bots can be one app (github-actions runs both), so the row names the run that is stuck."""
    state, text = reviewer(monkeypatch, "IN_PROGRESS", pushed_ago=pr_queue.STALL + 60, rollup="PENDING", name="build")
    assert state == "stalled" and text.startswith("github-actions build is in_progress, 61m after the push")
    assert "still reviewing" not in text and "re-run that check" in text


def test_a_pending_check_with_every_review_done_is_never_stalled(monkeypatch):
    assert reviewer(monkeypatch, "COMPLETED", pushed_ago=pr_queue.STALL + 60, rollup="PENDING", merge="BLOCKED") is None


def test_a_commit_pushed_long_after_it_was_made_is_timed_from_the_push(monkeypatch):
    assert reviewer(monkeypatch, "IN_PROGRESS", pushed_ago=60, committed_ago=pr_queue.STALL + 60) is None
    state, text = reviewer(monkeypatch, "IN_PROGRESS", pushed_ago=1800, committed_ago=pr_queue.STALL * 3)
    assert state == "reviewing" and "30m after the push" in text


def test_a_repo_that_reports_only_statuses_is_timed_from_its_first_status(monkeypatch):
    assert reviewer(monkeypatch, "IN_PROGRESS", pushed_ago=60, committed_ago=pr_queue.STALL * 3, statused=True) is None
    state, text = reviewer(monkeypatch, "IN_PROGRESS", pushed_ago=1800, committed_ago=pr_queue.STALL * 3, statused=True)
    assert state == "reviewing" and "30m after the push" in text


def test_a_review_that_stalls_at_one_head_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "reviewing", []), ("a", "reviewing", []), ("a", "stalled", [])]
    assert rows(monkeypatch, tmp_path, reads) == [("a", "reviewing", []), ("a", "stalled", [])]


def test_a_review_finished_long_after_the_push_is_clean(monkeypatch):
    state, text = reviewer(monkeypatch, "COMPLETED")
    assert state == "clean" and "run `board ready 7`" in text


def test_a_pr_waiting_on_the_user_is_pinged_once_per_head(monkeypatch, tmp_path):
    """One parked PR's rows flapped between a failed check and `board ready` at one head: 23 pings (2026-12-13)."""
    log, sent = [], []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: (pr["got"], "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    tickets = {7: {"id": "T1", "seat": None, "owner": "agent1", "state": "waiting"},
               8: {"id": "T2", "seat": "agent2", "owner": "agent2", "state": "taken"}}  # fmt: skip
    monkeypatch.setattr(pr_queue, "ticket", lambda run, t, number: tickets[number])
    monkeypatch.setattr(pr_queue.board, "fold", lambda events: {})
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) or True)
    started(log)

    def prs_at(head, got="clean"):
        return [{"number": n, "headRefOid": head, "state": "OPEN", "open": [], "got": got} for n in (7, 8)]

    def flap(head, *states):
        for got in states:
            pr_queue.record(tmp_path, {}, prs_at(head, got))
            pr_queue.ping(tmp_path, prs_at(head, got))

    flap("a" * 40, "failed", "clean", "failed", "clean")
    assert sum("(T1," in s for s in sent) == 1  # waiting: told once at this head
    assert sum("(T2," in s for s in sent) == 4  # taken: told of each row
    assert len([e for e in log if e["op"] == "clear" and e["pr"] == 7]) == 4  # every row still on the board page
    tickets[7]["state"] = "taken"
    pr_queue.ping(tmp_path, prs_at("a" * 40))  # the PRs as GitHub shows them, as main() hands them over
    pr_queue.ping(tmp_path, prs_at("a" * 40))
    assert sum("(T1," in s for s in sent) == 2  # unparked: told once where it stands, not each row skipped while it waited
    tickets[7]["state"] = "waiting"
    flap("b" * 40, "clean")
    assert sum("(T1," in s for s in sent) == 3  # a new head is news


def watched(monkeypatch, state="taken"):
    """A board log and the messages sent to the orchestrator, with GitHub and the roster stubbed: every PR is
    clear, and is on one ticket in `state`. A row is of the run "new" when written here; others are earlier runs'."""
    log, sent = [], []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, [e for e in log if e.get("run_id") == "new"]))
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: ("clean", "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend({**e, "run_id": "new"} for e in fn(None)))
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, number: {"id": "T1", "seat": None, "owner": "agent1", "state": state})
    monkeypatch.setattr(pr_queue.board, "fold", lambda events: {})
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by="minder": sent.append(text) or True)
    return log, sent


def at(head):
    return {"number": 7, "headRefOid": head, "state": "OPEN", "open": []}


def test_pr_queue_records_clear_but_does_not_ping_before_started(monkeypatch, tmp_path):
    log, sent = watched(monkeypatch)
    red = {"name": "main", "target": {"oid": "f" * 40, "statusCheckRollup": {"state": "FAILURE"}}}
    pr_queue.record(tmp_path, red, [at("a")])
    pr_queue.ping(tmp_path, [at("a")])
    assert [e["pr"] for e in log if e["op"] == "clear"] == [7]  # the board page is current
    assert sent == [] and not [e for e in log if e["op"] in ("pinged", "trunk")]  # no ping, no trunk alert
    log.append({**pr_queue.board.event("orchestrator", "started", pr_queue.board.NO_TICKET, text="first message"), "run_id": "new"})
    pr_queue.record(tmp_path, red, [at("a")])
    pr_queue.ping(tmp_path, [at("a")])
    assert len(sent) == 2 and sent[0].startswith("main is failing its checks at ffffffff in o/r.") and sent[1].startswith("Clear on GitHub at a")
    assert [e["pr"] for e in log if e["op"] == "clear"] == [7]  # still the one row, now told


def test_pr_queue_skips_stale_clear_row_for_closed_or_pushed_pr(monkeypatch, tmp_path):
    log, sent = watched(monkeypatch)
    started(log)
    pr_queue.record(tmp_path, {}, [at("aaa")])
    pr_queue.ping(tmp_path, [at("bbb")])  # pushed since: its checks are still running, so it has no row yet
    pr_queue.ping(tmp_path, [])  # closed or merged
    assert sent == []
    pr_queue.ping(tmp_path, [at("aaa")])  # the same head: still news
    assert len(sent) == 1 and "aaa" in sent[0]
    pr_queue.record(tmp_path, {}, [at("bbb")])
    pr_queue.ping(tmp_path, [at("bbb")])
    assert len(sent) == 2 and "bbb" in sent[1]


def test_pr_queue_carried_waiting_pr_does_not_reping_same_head(monkeypatch, tmp_path):
    log, sent = watched(monkeypatch, state="waiting")
    key = "k1"  # an earlier run told the orchestrator of PR 7 at head a
    before = [
        pr_queue.board.event("pr-queue", "clear", pr_queue.board.NO_TICKET, pr=7, head="a", state="clean", key=key, text="PR 7: left", repo="o/r"),
        pr_queue.board.event("pr-queue", "pinged", pr_queue.board.NO_TICKET, pr=7, key=key, text="told"),
    ]
    log.extend({**e, "run_id": "old"} for e in before)
    started(log)  # the new run's, on the same board
    pr_queue.record(tmp_path, {}, [at("a")])
    pr_queue.ping(tmp_path, [at("a")])
    assert sent == [] and [e["pr"] for e in log if e["op"] == "clear" and e["run_id"] == "new"] == [7]  # on the page, not told
    pr_queue.record(tmp_path, {}, [at("b")])
    pr_queue.ping(tmp_path, [at("b")])
    assert len(sent) == 1 and "Clear on GitHub at b" in sent[0]  # a new head is news


def test_pr_queue_wakes_immediately_on_fifo_nudge(monkeypatch, tmp_path):
    passes = []
    monkeypatch.setenv("TEAM_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "EVERY", 5)
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, len(passes) >= 1))  # it ends after one pass
    monkeypatch.setattr(pr_queue, "queue", lambda: passes.append(1) or ({}, []))
    monkeypatch.setattr(pr_queue, "record", lambda *a: None)
    monkeypatch.setattr(pr_queue, "ping", lambda *a: None)

    def after_the_first_pass():
        while not passes:
            time.sleep(0.005)
        wake.nudge(tmp_path, "pr_queue", b"p")  # `board put --pr` does this

    threading.Thread(target=after_the_first_pass, daemon=True).start()
    began = time.monotonic()
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert time.monotonic() - began < pr_queue.EVERY / 2  # asleep in `wait`, it woke at the nudge, not at EVERY


def test_pr_queue_reads_once_for_a_nudge_sent_before_its_first_read(monkeypatch, tmp_path):
    passes, opened = [], wake.open_fifo

    def nudged_as_it_opens(run, name):  # a board change between the watcher's start and its first read
        fds = opened(run, name)
        wake.nudge(run, name, b"p")
        return fds

    monkeypatch.setenv("TEAM_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "EVERY", 0.3)
    monkeypatch.setattr(pr_queue.wake, "open_fifo", nudged_as_it_opens)
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, len(passes) >= 2))
    monkeypatch.setattr(pr_queue, "queue", lambda: passes.append(time.monotonic()) or ({}, []))
    monkeypatch.setattr(pr_queue, "record", lambda *a: None)
    monkeypatch.setattr(pr_queue, "ping", lambda *a: None)
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert passes[1] - passes[0] >= pr_queue.EVERY * 0.9  # the first read had it: the second waits its time


def test_pr_queue_reads_each_minute_when_its_wake_pipe_cannot_be_made(monkeypatch, tmp_path):
    passes, said = [], []
    monkeypatch.setenv("TEAM_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "EVERY", 0.2)
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, len(passes) >= 2))
    monkeypatch.setattr(pr_queue, "queue", lambda: passes.append(time.monotonic()) or ({}, []))
    monkeypatch.setattr(pr_queue, "record", lambda *a: None)
    monkeypatch.setattr(pr_queue, "ping", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "complain", said.append)
    (tmp_path / "locks" / "pr_queue.wake").mkdir(parents=True)  # a folder where the pipe goes: it cannot be made
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert len(passes) == 2 and len(said) == 1 and "no wake pipe" in said[0]  # it read twice, and said why once
    assert passes[1] - passes[0] >= pr_queue.EVERY * 0.9  # with no pipe to wake it, it slept the minute out


def done(monkeypatch, compares: dict, was: dict | None = None, after: dict | None = None) -> tuple[str, str] | None:
    """clear() of a PR GitHub is done with (checks passed, every bot reviewed, no threads), on base `main` at tip
    b1, with `compares` as GitHub's answers to each compare it asks for; a compare not in it fails as GitHub would.
    `after` gets the PR as clear() left it."""
    monkeypatch.setattr(pr_queue.minder, "unfinished", lambda number, cwd: [])

    def compare(base, head):
        if (base, head) not in compares:
            raise pr_queue.board.BoardError("gh could not compare")
        return compares[(base, head)]

    monkeypatch.setattr(pr_queue, "compare", compare)
    tip = {"committedDate": "2020-01-01T00:00:00+00:00", "statusCheckRollup": {"state": "SUCCESS"}}
    pr = {"number": 7, "headRefOid": "h1", "baseRefName": "main", "baseRefOid": "b1", "mergeable": "MERGEABLE",
          "mergeStateStatus": "CLEAN", "open": [], "commits": {"nodes": [{"commit": tip}]}}  # fmt: skip
    got = pr_queue.clear(pr, was)
    (after if after is not None else {}).update(pr)
    return got


def files(*names):
    return [{"filename": n} for n in names]


def test_a_comparison_is_not_asked_again_while_neither_tip_moved(monkeypatch):
    was = {"head": "h1", "base": "b1", "state": "stale", "text": "PR 7: main has changed a.py"}
    assert done(monkeypatch, {}, was)[0] == "stale"  # every compare would fail, so stale is the earlier answer


def test_a_comparison_is_asked_again_once_the_base_moved(monkeypatch):
    was = {"head": "h1", "base": "b0", "state": "stale", "text": "PR 7: main has changed a.py"}
    assert done(monkeypatch, {}, was)[0] == "clean"


def test_a_failed_comparison_is_not_kept_as_an_answer(monkeypatch):
    after: dict = {}
    assert done(monkeypatch, {}, after=after)[0] == "clean"  # a failed read never holds a PR up
    assert "compared" not in after  # so the next minute asks GitHub again


def test_the_base_is_compared_at_the_tip_the_queue_read(monkeypatch):
    """main moving between the queue's read and the compare would pair one tip's answer with another's oid."""
    after: dict = {}
    done(monkeypatch, {("h1", "b1"): {"ahead_by": 0, "files": []}}, after=after)  # a compare of `main` would fail
    assert after["compared"] == "b1"


def test_a_base_that_moved_under_the_same_answer_is_a_row_told_once(monkeypatch, tmp_path):
    log: list[dict] = []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)

    def clear(pr, was=None):  # GitHub answered for each tip but the one read that failed
        if pr["baseRefOid"] != "fails":
            pr["compared"] = pr["baseRefOid"]
        return "clean", "left"

    monkeypatch.setattr(pr_queue, "clear", clear)
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    for base in ("b1", "b1", "fails", "b2"):
        pr_queue.record(tmp_path, {}, [{"number": 7, "headRefOid": "h1", "baseRefOid": base, "open": []}])
    assert [e["base"] for e in log] == ["b1", "b2"]  # a failed read writes nothing; an answer keeps its tip
    assert log[0]["key"] == log[1]["key"]  # the same news: its ping is not sent again


def test_a_pr_whose_base_changed_its_files_since_it_branched_is_stale(monkeypatch):
    compares = {
        ("h1", "b1"): {"ahead_by": 2, "merge_base_commit": {"sha": "mb"}, "files": files("a.py", "README.md")},
        ("mb", "h1"): {"ahead_by": 1, "files": files("a.py", "b.py")},
    }
    state, text = done(monkeypatch, compares)
    assert state == "stale" and "main has changed a.py since" in text and "rebase onto main" in text
    assert "b.py" not in text and "README.md" not in text


def test_a_file_the_base_renamed_while_the_pr_changed_it_is_stale(monkeypatch):
    compares = {
        ("h1", "b1"): {"ahead_by": 1, "merge_base_commit": {"sha": "mb"},
                         "files": [{"filename": "new.py", "previous_filename": "old.py"}]},
        ("mb", "h1"): {"ahead_by": 1, "files": files("old.py")},
    }  # fmt: skip
    state, text = done(monkeypatch, compares)
    assert state == "stale" and "old.py" in text


def test_every_overlapping_file_is_named(monkeypatch):
    names = [f"f{i}.py" for i in range(7)]
    compares = {
        ("h1", "b1"): {"ahead_by": 1, "merge_base_commit": {"sha": "mb"}, "files": files(*names)},
        ("mb", "h1"): {"ahead_by": 1, "files": files(*names)},
    }
    state, text = done(monkeypatch, compares)
    assert state == "stale" and all(n in text for n in names) and "more" not in text


def test_a_comparison_github_cut_short_is_stale_as_unknown(monkeypatch):
    """GitHub lists at most 300 files: a shared file can be among the ones it left out."""
    full = files(*(f"m{i}.py" for i in range(pr_queue.COMPARE_FILES)))
    compares = {
        ("h1", "b1"): {"ahead_by": 40, "merge_base_commit": {"sha": "mb"}, "files": full},
        ("mb", "h1"): {"ahead_by": 1, "files": files("a.py")},
    }
    state, text = done(monkeypatch, compares)
    assert state == "stale" and "unknown" in text and "rebase onto main" in text


def test_a_pr_whose_base_moved_elsewhere_is_clean(monkeypatch):
    compares = {
        ("h1", "b1"): {"ahead_by": 3, "merge_base_commit": {"sha": "mb"}, "files": files("README.md")},
        ("mb", "h1"): {"ahead_by": 1, "files": files("a.py")},
    }
    assert done(monkeypatch, compares)[0] == "clean"


def test_a_pr_whose_base_changed_only_the_same_markdown_is_clean(monkeypatch):
    """Every PR adds a CHANGELOG line: that alone is no reason to rebase and restart the review bots."""
    compares = {
        ("h1", "b1"): {"ahead_by": 2, "merge_base_commit": {"sha": "mb"}, "files": files("CHANGELOG.md", "x/SKILL.md")},
        ("mb", "h1"): {"ahead_by": 1, "files": files("CHANGELOG.md", "x/SKILL.md", "a.py")},
    }
    assert done(monkeypatch, compares)[0] == "clean"


def test_a_pr_level_with_its_base_is_clean_without_reading_its_files(monkeypatch):
    compares = {("h1", "b1"): {"ahead_by": 0, "merge_base_commit": {"sha": "mb"}, "files": []}}
    assert done(monkeypatch, compares)[0] == "clean"  # a second compare would raise


def test_a_compare_github_refuses_leaves_the_pr_clean(monkeypatch):
    assert done(monkeypatch, {})[0] == "clean"


def test_a_pr_on_no_ticket_is_looked_at_only_when_others_are(monkeypatch, tmp_path):
    log, asked = [], []
    tickets = [{"id": "A", "pr": 7, "worktree": None}]
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.board, "fold", lambda events: {t["id"]: t for t in tickets})
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": "/home"})
    monkeypatch.setattr(pr_queue.board, "remotes", lambda cwd: frozenset(["o/r"]))
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr, was=None: asked.append(pr["number"]) or ("clean", "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))

    def read(others):
        asked.clear()
        pr_queue.record(tmp_path, {}, [{"number": n, "headRefOid": "a", "open": []} for n in (7, 8)], others)
        return list(asked)

    assert read(False) == [7] and [e["pr"] for e in log] == [7]
    assert read(True) == [7, 8] and [e["pr"] for e in log] == [7, 8]
    tickets.append({"id": "B", "pr": 8, "worktree": None})  # a seat attached it between two reads
    assert read(False) == [7, 8]


def test_the_queue_reads_other_prs_first_and_every_tenth_time_and_outlives_a_bad_reply(monkeypatch, tmp_path):
    others, said = [], []

    def record(run, ref, prs, all_prs):
        others.append(all_prs)
        if len(others) == 1:
            None.get("number")  # as a null in GitHub's reply did

    monkeypatch.setenv("TEAM_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "EVERY", 0)
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, len(others) >= 12))
    monkeypatch.setattr(pr_queue, "queue", lambda: ({}, []))
    monkeypatch.setattr(pr_queue, "record", record)
    monkeypatch.setattr(pr_queue, "ping", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "complain", said.append)
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert [i for i, full in enumerate(others) if full] == [0, 10]
    assert len(said) == 1 and "AttributeError" in said[0]


def test_a_null_check_suite_does_not_time_the_push():
    commit = {"committedDate": "2026-01-01T00:00:00Z", "checkSuites": {"nodes": [None, {"createdAt": "2026-01-02T00:00:00Z"}]}}
    assert pr_queue.pushed_at(commit) == "2026-01-02T00:00:00Z"


# ------------------------------------------------------------------- PRs of the run's tickets in other repos


def clone(folder: Path, **remotes: str) -> str:
    """A worktree with these remotes (remote=OWNER/NAME), on the branch `work`."""
    subprocess.run(["git", "init", "-q", "-b", "work", str(folder)], check=True)
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(folder), *who, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    for remote, repo in remotes.items():
        subprocess.run(["git", "-C", str(folder), "remote", "add", remote, f"git@github.com:{repo}.git"], check=True)
    return str(folder)


def on(tid: str, pr: int | None, worktree: str | None, state: str = "review", outcome: dict | None = None) -> dict:
    """A ticket as board.fold gives it, with the fields the queue reads."""
    return {"id": tid, "pr": pr, "worktree": worktree, "state": state, "outcome": outcome, "seat": None, "owner": "agent1"}


def many(monkeypatch, tmp_path, tickets, prs, refused=()):
    """One pass of main() over `prs` (repo -> its open PRs), and what it asked GitHub: the repos read, each but the
    first with the PR numbers asked for, the PRs looked at in each, what was sent and what was complained of. The run
    was started in a clone of o/first."""
    log, read, looked, sent, said = [], [], [], [], []
    monkeypatch.delenv("TEAM_REPO", raising=False)
    monkeypatch.setenv("GH_REPO", "o/before")
    home = clone(tmp_path / "home", origin="o/first")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.board, "fold", lambda events: {t["id"]: t for t in tickets})
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, False))
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": home})
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))

    def queue(only=None):
        repo = pr_queue.os.environ["GH_REPO"]
        read.append(repo if only is None else (repo, only))
        if repo in refused:
            raise pr_queue.board.BoardError(f"{repo} refused")
        return {}, [p for p in prs.get(repo, []) if only is None or p["number"] in only]

    def clear(pr, was=None):
        looked.append((pr_queue.os.environ["GH_REPO"], pr["number"]))
        return "threads" if pr["open"] else "clean", "left"

    monkeypatch.setattr(pr_queue, "queue", queue)
    monkeypatch.setattr(pr_queue, "clear", clear)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue.minder, "words", lambda key, cwd: f"what {key} says")
    monkeypatch.setattr(pr_queue.minder, "complain", said.append)
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) or True)
    started(log)

    def once():
        run = tmp_path / "run"
        run.mkdir(exist_ok=True)
        assert pr_queue.main(["--run", str(run), "--once"]) == 0

    once()
    return once, read, looked, sent, said


def pr(number: int, *threads: str, branch: str = "work", head: str = "a" * 40) -> dict:
    return {"number": number, "headRefName": branch, "headRefOid": head, "state": "OPEN", "open": list(threads)}


def test_a_second_repo_with_a_tickets_pr_is_read_after_the_first(monkeypatch, tmp_path):
    two = clone(tmp_path / "two", origin="o/Second")
    prs = {"o/first": [pr(7), pr(8)], "o/second": [pr(7, "PRRT_x"), pr(9)]}
    tickets = [on("T1", 7, str(tmp_path / "home")), on("T2", 7, two)]
    once, read, looked, sent, said = many(monkeypatch, tmp_path, tickets, prs)
    assert read == ["o/first", ("o/second", [7])] and said == []
    assert looked == [("o/first", 7), ("o/first", 8), ("o/second", 7)]  # its PR 9 is on no ticket
    assert len(sent) == 2 and "(T1, agent1's)" in sent[0] and "--repo" not in sent[0]  # one number, two repos
    first, *rest = sent[1].split("\n\n")
    assert "(T2, agent1's)" in first and first.endswith("It is in o/second: pass `--repo o/second` to `gh` and `board ready`.")
    assert rest[0] == "thread PRRT_x\nwhat PRRT_x says"
    once()
    assert len(sent) == 2  # each is told once


def test_the_message_names_each_open_thread_in_the_first_repo_too(monkeypatch, tmp_path):
    tickets = [on("T1", 7, str(tmp_path / "home"))]
    *_, sent, _ = many(monkeypatch, tmp_path, tickets, {"o/first": [pr(7, "PRRT_x", "PRRT_y")]})
    assert len(sent) == 1 and "\n\nthread PRRT_x\nwhat PRRT_x says\n\nthread PRRT_y\nwhat PRRT_y says\n\n" in sent[0]


def test_only_an_unmerged_pr_not_in_the_first_repo_is_asked_for_elsewhere(monkeypatch, tmp_path):
    fork = clone(tmp_path / "fork", origin="me/first", upstream="O/First")
    two, also = clone(tmp_path / "two", origin="o/second"), clone(tmp_path / "also", origin="O/Second")
    over = [clone(tmp_path / n, origin=f"o/{n}") for n in ("done", "blocked", "merged", "none")]
    tickets = [
        on("T1", 7, fork), on("T2", 8, two), on("T3", 9, also, "taken"), on("T4", 10, over[0], "done"),
        on("T5", 11, over[1], "blocked"), on("T6", 12, over[2], outcome={"pr": 12}), on("T7", None, over[3], "taken"),
        on("T8", 13, str(tmp_path / "gone")), on("T9", 14, None),
    ]  # fmt: skip
    _, read, *_ = many(monkeypatch, tmp_path, tickets, {"o/first": [pr(7)]})
    assert read == ["o/first", ("o/second", [8, 9])]


@pytest.mark.parametrize("its", ["me/second", "o/second"])
def test_the_pr_of_a_fork_is_found_in_the_fork_or_its_upstream(monkeypatch, tmp_path, its):
    fork = clone(tmp_path / "fork", origin="me/second", upstream="o/second")
    _, read, looked, sent, _ = many(monkeypatch, tmp_path, [on("T2", 7, fork)], {its: [pr(7)]})
    assert read == ["o/first", ("me/second", [7]), ("o/second", [7])]
    assert looked == [(its, 7)] and len(sent) == 1 and f"It is in {its}:" in sent[0]


def test_a_pr_of_the_same_number_in_the_other_repo_of_a_fork_is_not_the_tickets(monkeypatch, tmp_path):
    fork = clone(tmp_path / "fork", origin="me/second", upstream="o/second")
    head = subprocess.run(["git", "-C", fork, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "-C", fork, "branch", "main"], check=True)
    theirs = pr(7, "PRRT_x", branch="main")  # a stranger's PR from their main, a branch this clone has too
    for n, mine in enumerate((pr(7), pr(7, branch="pushed-by-another-name", head=head))):
        prs = {"me/second": [mine], "o/second": [theirs]}
        *_, looked, sent, _ = many(monkeypatch, tmp_path / str(n), [on("T2", 7, fork)], prs)
        assert looked == [("me/second", 7)] and len(sent) == 1 and "It is in me/second:" in sent[0]
    first = clone(tmp_path / "first", origin="me/first", upstream="o/first")  # the run's own repo has another's PR 7
    subprocess.run(["git", "-C", first, "branch", "main"], check=True)
    prs = {"o/first": [theirs], "me/first": [pr(7)]}
    _, read, _, sent, _ = many(monkeypatch, tmp_path / "2", [on("T2", 7, first)], prs)
    assert read == ["o/first", ("me/first", [7])] and len(sent) == 1 and "It is in me/first:" in sent[0]


def test_a_pr_two_tickets_share_is_asked_for_once(monkeypatch, tmp_path):
    second = clone(tmp_path / "second", origin="o/second")
    tickets = [on("T2", 7, second), on("T3", 7, second)]
    _, read, looked, sent, _ = many(monkeypatch, tmp_path, tickets, {"o/second": [pr(7)]})
    assert read == ["o/first", ("o/second", [7])] and looked == [("o/second", 7)] and len(sent) == 1


def test_a_pr_not_open_in_the_first_repo_is_asked_for_in_the_worktrees_other_repos(monkeypatch, tmp_path):
    fork = clone(tmp_path / "fork", origin="o/first", upstream="up/first")
    _, read, looked, sent, _ = many(monkeypatch, tmp_path, [on("T2", 7, fork)], {"o/first": [pr(8)], "up/first": [pr(7)]})
    assert read == ["o/first", ("up/first", [7])] and looked[-1] == ("up/first", 7) and len(sent) == 1
    _, read, _, sent, _ = many(monkeypatch, tmp_path / "b", [on("T2", 7, fork)], {"up/first": [pr(7)]}, refused=("o/first",))
    assert read == ["o/first", ("up/first", [7])] and len(sent) == 1  # GitHub refused the first repo only


def test_only_the_asked_for_open_prs_of_another_repo_are_read(monkeypatch):
    """A big upstream's every open PR took over two minutes to read, each minute."""
    asked = []
    trunk = {"name": "main", "target": {"oid": "f" * 40}}

    def gh(variables, cwd, repo, query):
        asked.append(variables)
        assert "pullRequests(" not in query
        if (n := variables["number"]) == 9:
            raise pr_queue.board.BoardError("gh could not read the PR: gh: Could not resolve to a PullRequest with the number of 9.")
        node = {"number": n, "state": "OPEN" if n == 7 else "MERGED", "reviewThreads": {"totalCount": 1, "nodes": [{"id": "x", "isResolved": False}]}}
        return {"data": {"repository": {"defaultBranchRef": trunk, "pullRequest": node}}}

    monkeypatch.setattr(pr_queue.board, "gh_graphql", gh)
    ref, prs = pr_queue.queue([7, 8, 9])
    assert ref == trunk and [(p["number"], p["open"]) for p in prs] == [(7, ["x"])]
    assert asked == [{"number": 7}, {"number": 8}, {"number": 9}]
    assert pr_queue.queue([8, 9]) == ({}, [])  # a repo with none of the run's PRs: its default branch is not the run's
    monkeypatch.setattr(pr_queue.board, "gh_graphql", lambda *a: (_ for _ in ()).throw(pr_queue.board.BoardError("HTTP 502")))
    with pytest.raises(pr_queue.board.BoardError, match="502"):
        pr_queue.queue([7])


def test_a_refused_read_of_the_first_repo_leaves_the_second_one_read(monkeypatch, tmp_path):
    two = clone(tmp_path / "two", origin="o/second")
    _, read, looked, sent, said = many(monkeypatch, tmp_path, [on("T2", 7, two)], {"o/second": [pr(7)]}, refused=("o/first",))
    assert read == ["o/first", ("o/second", [7])] and looked == [("o/second", 7)]
    assert len(sent) == 1 and said == ["pr_queue: o/first refused"]


def test_pr_queue_pauses_on_ended_resumes_after_left_resume_and_catches_refused(monkeypatch, tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "agents.json").write_text('{"run": "t", "agents": {"orchestrator": {"role": "orchestrator"}}}')
    (run / "ended").write_text("2026-12-26T00:00:00Z\n")
    called = []
    waits = []
    session_gone = [False]
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda r: (None, session_gone[0]))
    monkeypatch.setattr(pr_queue, "queue", lambda *a, **kw: called.append(a) or ("main", []))
    monkeypatch.setattr(pr_queue, "record", lambda *a, **kw: None)
    monkeypatch.setattr(pr_queue, "ping", lambda *a, **kw: None)
    monkeypatch.setattr(pr_queue, "elsewhere", lambda *a, **kw: {})

    def fake_wait(rfd, timeout):
        waits.append(timeout)
        if len(waits) == 1:
            assert called == []
            assert pr_queue.board.main(["--run", str(run), "--seat", "user", "left", "--resume"]) == 0
            return {"resume"}
        session_gone[0] = True
        return set()

    monkeypatch.setattr(pr_queue.wake, "wait", fake_wait)
    assert pr_queue.main(["--run", str(run), "--repo", "o/r"]) == 0
    assert len(waits) == 2 and len(called) == 1

    # With --once and run/ended, pr_queue exits cleanly without polling GitHub.
    called.clear()
    session_gone[0] = False
    (run / "ended").write_text("2026-12-26T00:00:00Z\n")
    assert pr_queue.main(["--run", str(run), "--repo", "o/r", "--once"]) == 0
    assert called == []

    said = []
    monkeypatch.setattr(pr_queue.minder, "complain", said.append)
    with pr_queue.asked_again():
        raise pr_queue.board.Refused("the team has ended")
    assert said == ["pr_queue: the team has ended"]


def outage_harness(monkeypatch, tmp_path, outcomes, *, is_started=True, send_ok=None):
    """Run pr_queue.main() over a scripted sequence of queue() outcomes ('ok' or an Exception)."""
    log: list[dict] = []
    sent: list[tuple[str, str, str]] = []
    said: list[str] = []
    if is_started:
        started(log)
    steps = list(outcomes)

    def live_reading(run):
        return None, not steps

    def fake_queue(only=None):
        step = steps.pop(0)
        if callable(step):
            step(log)
            step = steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return {}, []

    def fake_send(run, to, text, by="minder"):
        ok = send_ok.pop(0) if send_ok else True
        sent.append((to, by, text))
        return ok

    monkeypatch.setenv("TEAM_REPO", "O/R")
    monkeypatch.setattr(pr_queue, "EVERY", 0)
    monkeypatch.setattr(pr_queue.board, "live_reading", live_reading)
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    monkeypatch.setattr(pr_queue, "queue", fake_queue)
    monkeypatch.setattr(pr_queue, "record", lambda *a: None)
    monkeypatch.setattr(pr_queue, "ping", lambda *a: None)
    monkeypatch.setattr(pr_queue, "elsewhere", lambda *a: {})
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", fake_send)
    monkeypatch.setattr(pr_queue.minder, "complain", said.append)
    return log, sent, said


def test_pr_queue_ignores_transient_github_failures_below_outage_threshold(monkeypatch, tmp_path):
    assert pr_queue.OUTAGE_FAILS == 3
    err = pr_queue.board.BoardError("HTTP 502 Bad Gateway")
    log, sent, said = outage_harness(monkeypatch, tmp_path, [err, err, "ok", err, err, "ok"])
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert [e["op"] for e in log if e["op"] in ("github_down", "github_up")] == []
    assert sent == []
    assert len(said) == 4


def test_pr_queue_alerts_once_on_consecutive_github_failures_redacts_secrets_and_recovers(monkeypatch, tmp_path):
    secret = f"ghp_{'b2' * 18}"
    err = pr_queue.board.BoardError(f"HTTP 403 Forbidden using {secret}")
    # Fail 3 times (send fails on 3rd -> no github_down yet), fail 4th (send succeeds -> github_down),
    # fail 5th (no duplicate), recover on 6th (github_up + recovery notice), succeed on 7th (no duplicate).
    log, sent, said = outage_harness(
        monkeypatch,
        tmp_path,
        [err, err, err, err, err, "ok", "ok"],
        send_ok=[False, True, True],
    )
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    ops = [(e["op"], e.get("repo"), e["by"]) for e in log if e["op"] in ("github_down", "github_up")]
    assert ops == [("github_down", "o/r", "pr-queue"), ("github_up", "o/r", "pr-queue")]
    assert all(secret not in str(e) for e in log)
    assert all(secret not in line for line in said)
    # 2 alert attempts (first returned False, second returned True) + 1 recovery notice
    assert len(sent) == 3
    assert all(to == "orchestrator" and by == "pr-queue" for to, by, _ in sent)
    assert "[secret hidden]" in sent[1][2] and secret not in sent[1][2]
    assert "answer again" in sent[2][2]

    # Restart while already down: state in board prevents duplicate github_down or duplicate alert.
    log.append(pr_queue.board.event("pr-queue", "github_down", pr_queue.board.NO_TICKET, repo="o/r", told=True, text="down"))
    sent.clear()
    steps = [err, err, err, err]
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, not steps))
    monkeypatch.setattr(pr_queue, "queue", lambda only=None: (_ for _ in ()).throw(steps.pop(0)))
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert sent == []
    assert [e["op"] for e in log if e["op"] == "github_down"] == ["github_down", "github_down"]


def test_pr_queue_records_github_down_before_started_and_alerts_once_started(monkeypatch, tmp_path):
    err = OSError("network unreachable")
    # 3 failures before orchestrator_started -> records github_down for Mac downs.sql, sends nothing;
    # 4th failure before started -> no duplicate; then started() happens; 5th failure sends alert once;
    # 6th failure does not duplicate alert or github_down.
    log, sent, _ = outage_harness(
        monkeypatch,
        tmp_path,
        [err, err, err, err, lambda evs: started(evs), err, err],
        is_started=False,
    )
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    downs = [e for e in log if e["op"] == "github_down"]
    assert len(downs) == 1 and downs[0]["by"] == "pr-queue" and downs[0]["repo"] == "o/r"
    assert len(sent) == 1 and sent[0][1] == "pr-queue" and "network unreachable" in sent[0][2]
    assert [e["op"] for e in log if e["op"] == "pinged"] == ["pinged"]


def test_pr_queue_tracks_github_outage_state_per_repo(monkeypatch, tmp_path):
    log, sent, _ = outage_harness(monkeypatch, tmp_path, ["ok", "ok", "ok"])
    monkeypatch.setattr(pr_queue, "elsewhere", lambda run, first, seen: {"o/Second": [7]})

    def fake_queue(only=None):
        if only is not None:
            raise pr_queue.board.BoardError("HTTP 403 on second repo")
        return {}, []

    steps = [1, 2, 3]
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, not steps))
    monkeypatch.setattr(pr_queue, "queue", lambda only=None: (steps.pop(0), ({}, []))[1] if only is None else fake_queue(only))
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    downs = [(e["op"], e.get("repo")) for e in log if e["op"] == "github_down"]
    assert downs == [("github_down", "o/second")]
    assert len(sent) == 1 and "o/Second" in sent[0][2]
