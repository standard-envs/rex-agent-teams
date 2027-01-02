"""board.py: take one, put one; holders; needs; drops keep the place; grades and report cards; the
lock under concurrent takes; a view that fails writes nothing; epic import; worktree recovery."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import board
import rexstub

PR_NEEDS = board.pr_needs  # conftest.py stands in for it

SID = "session:0000-team"
ROSTER = {
    "run": "t",
    "transport": "rex",
    "session": SID,
    "workspace": "Mac Orchestra",
    "agents": {
        "orchestrator": {"tab_title": "orchestrator", "role": "orchestrator", "block": "block:0000-1", "model": "fable", "command": "claude"},
        "agent1": {"tab_title": "agent1", "block": "block:0000-2", "model": "opus", "command": "claude"},
        "agent4": {"tab_title": "agent4", "block": "block:0000-3", "model": "sol", "command": "codex"},
    },
}  # fmt: skip


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.delenv("TEAM_RUN", raising=False)
    monkeypatch.setenv("GH_REPO", "owner/repo")  # tickets here have no worktree to read it from
    monkeypatch.setenv(
        "BOARD_LIVE", "0"
    )  # the live-tab tests switch it on with a fake rex
    r = tmp_path / "run"
    r.mkdir()
    (r / "agents.json").write_text(json.dumps(ROSTER))
    return r


def b(run: Path, *argv: str) -> int:
    return board.main(["--run", str(run), *argv])


def tickets(run: Path) -> dict:
    return board.fold(board.read_events(run)[0])


def test_a_seat_holds_one_ticket_and_takes_the_first_ready_one(run, capsys):
    assert b(run, "add", "first", "--seat", "user") == 0
    assert b(run, "add", "urgent", "--prio", "1", "--seat", "user") == 0
    assert b(run, "take", "--seat", "agent1") == 0
    assert "agent1 took T2: urgent" in capsys.readouterr().out  # prio first
    assert b(run, "take", "--seat", "agent1") == 1
    assert "agent1 holds T2" in capsys.readouterr().err
    assert b(run, "take", "T2", "--seat", "agent4") == 1
    assert "T2 is taken by agent1" in capsys.readouterr().err
    assert b(run, "put", "T2", "--seat", "agent4") == 1  # not the holder
    assert b(run, "put", "T2", "PR up", "--pr", "7", "--seat", "agent1") == 0
    t = tickets(run)["T2"]
    assert (t["state"], t["seat"], t["owner"], t["pr"]) == ("review", None, "agent1", 7)
    assert b(run, "take", "--seat", "agent1") == 0  # free again, takes the next
    assert tickets(run)["T1"]["seat"] == "agent1"


def test_needs_hold_a_ticket_until_they_are_done(run, capsys):
    b(run, "add", "base", "--seat", "user")
    b(run, "add", "on top", "--needs", "T1", "--seat", "user")
    assert b(run, "add", "bad", "--needs", "T9", "--seat", "user") == 2
    b(run, "take", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "take", "--seat", "agent4") == 1
    assert "nothing is ready" in capsys.readouterr().err
    assert b(run, "take", "T2", "--seat", "agent4") == 1
    assert "waits on T1 (taken)" in capsys.readouterr().err
    b(run, "put", "T1", "--done", "--seat", "agent1")
    assert b(run, "take", "--seat", "agent4") == 0
    assert tickets(run)["T2"]["seat"] == "agent4"


def test_a_drop_keeps_the_place_and_the_next_seat_sees_the_history(run, capsys):
    b(run, "add", "slow page", "--seat", "user")
    b(run, "take", "--seat", "agent4")
    wt = run / "wt"
    wt.mkdir()
    b(
        run,
        "note",
        "T1",
        "red test written",
        "--branch",
        "eq/slow",
        "--worktree",
        str(wt),
        "--seat",
        "agent4",
    )
    assert b(run, "drop", "T1", "out of context", "--seat", "agent4") == 0
    capsys.readouterr()
    assert b(run, "take", "--seat", "agent1") == 0
    out = capsys.readouterr().out
    assert "branch: eq/slow" in out and f"worktree: {wt.resolve()}" in out
    assert "agent4: red test written" in out and "agent4: out of context" in out


def test_block_and_waiting_on_the_user_free_the_seat(run):
    b(run, "add", "a", "--seat", "user")
    b(run, "add", "b", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "block", "T1", "needs a ruling", "--human", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["state"] == "waiting"
    assert (
        b(run, "block", "T2", "later", "--seat", "agent1") == 1
    )  # open: orchestrator only
    assert b(run, "block", "T2", "later", "--seat", "orchestrator") == 0
    assert b(run, "reopen", "T1", "answered", "--seat", "agent4") == 1  # not the owner
    assert b(run, "reopen", "T1", "answered", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["state"] == "open"


BLOCK_R, BLOCK_S = ["--run", "<run>"], ["--seat", "agent1"]


@pytest.mark.parametrize("human", [[], ["--human"]], ids=["plain", "human"])
@pytest.mark.parametrize("order", [
    lambda h: [*BLOCK_R, *BLOCK_S, "block", "T1", *h, "new reason"],
    lambda h: [*BLOCK_S, *BLOCK_R, "block", *h, "T1", "new reason"],
    lambda h: ["block", *BLOCK_S, *BLOCK_R, "T1", "new reason", *h],
    lambda h: ["block", "T1", "new reason", *h, *BLOCK_R, *BLOCK_S],
    lambda h: ["block", "T1", *h, "new reason", *BLOCK_S, *BLOCK_R],
    lambda h: [*BLOCK_R, "block", "T1", "new reason", *BLOCK_S, *h],
], ids=["before", "seat-first", "after-verb", "after-reason", "human-first", "split"])
def test_block_on_a_blocked_ticket_replaces_its_reason(run, order, human):
    b(run, "add", "a", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "block", "T1", "old reason", "--seat", "agent1") == 0

    def card() -> dict:
        got = board.cards(board.read_events(run)[0], tickets(run))["seats"]["agent1"]
        return {k: v for k, v in got.items() if k != "last"}

    before = card()
    assert board.main([str(run) if w == "<run>" else w for w in order(human)]) == 0
    t = tickets(run)["T1"]
    assert (t["state"], t["last"]["text"], t["reopens"]) == ("waiting" if human else "blocked", "new reason", 0)
    assert card() == before


def test_only_the_last_holder_or_the_orchestrator_changes_a_block_and_never_a_question(run, capsys):
    b(run, "add", "a", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "block", "T1", "old reason", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "block", "T1", "mine now", "--seat", "agent4") == 1
    assert "was last held by agent1" in capsys.readouterr().err
    assert tickets(run)["T1"]["last"]["text"] == "old reason"
    assert b(run, "block", "T1", "still working", "--human", "--keep", "--seat", "agent1") == 1  # nobody has it
    key = "sk-ant-api03-" + "A" * 40
    assert b(run, "block", "T1", f"waits on {key}", "--seat", "orchestrator") == 0
    assert tickets(run)["T1"]["last"]["text"] == "waits on [secret hidden]"
    assert b(run, "block", "T1", f"{'long ' * 70}{key}", "--seat", "orchestrator") == 0  # kept whole in notes/
    assert not [p for p in run.rglob("*") if p.is_file() and key in p.read_text()]
    assert b(run, "block", "T1", "which one, a or b?", "--human", "--seat", "orchestrator") == 0
    assert b(run, "block", "T1", "another", "--seat", "orchestrator") == 1  # --human replaces it: the next test
    assert tickets(run)["T1"]["state"] == "waiting"
    assert b(run, "done", "T1", "--seat", "user") == 0
    for more in ([], ["--human"]):
        assert b(run, "block", "T1", "another", *more, "--seat", "orchestrator") == 1
    assert tickets(run)["T1"]["state"] == "done"


def test_the_orchestrator_replaces_a_waiting_question_and_done_closes_it_with_no_reopen(run, capsys):
    b(run, "add", "QUESTION: a or b?", "--id", "ASK-x", "--seat", "orchestrator")
    assert b(run, "block", "ASK-x", "a or b?", "--human", "--seat", "orchestrator") == 0
    at, chief, ask = ["--run", str(run)], ["--seat", "orchestrator"], ["--human"]
    for n, argv in enumerate((
        [*at, *chief, "block", *ask, "ASK-x", "Q"],
        [*chief, *at, "block", "ASK-x", "Q", *ask],
        [*at, "block", *chief, *ask, "ASK-x", "Q"],
        [*chief, "block", *ask, *at, "ASK-x", "Q"],
        ["block", *at, *chief, *ask, "ASK-x", "Q"],
        ["block", *ask, *chief, "ASK-x", "Q", *at],
        ["block", "ASK-x", "Q", *ask, *chief, *at],
        ["block", "ASK-x", "Q", *at, *chief, *ask],
    )):
        assert board.main([f"b or c, {n}?" if a == "Q" else a for a in argv]) == 0
        t = tickets(run)["ASK-x"]
        assert (t["state"], t["last"]["text"], t["reopens"]) == ("waiting", f"b or c, {n}?", 0)
    capsys.readouterr()
    assert b(run, "block", "ASK-x", "mine", "--human", "--seat", "agent1") == 1
    assert "only the orchestrator or" in capsys.readouterr().err
    assert b(run, "block", "ASK-x", "off the list", *chief) == 1
    assert (tickets(run)["ASK-x"]["state"], tickets(run)["ASK-x"]["last"]["text"]) == ("waiting", "b or c, 7?")
    key = "sk-ant-api03-" + "A" * 40
    for text in (f"use {key}?", f"{'long ' * 70}{key}"):  # the second is kept whole in notes/
        assert b(run, "block", "ASK-x", text, *ask, *chief) == 0
    assert not [p for p in run.rglob("*") if p.is_file() and key in p.read_text()]
    assert b(run, "done", "ASK-x", "c", *chief) == 0
    assert (tickets(run)["ASK-x"]["state"], tickets(run)["ASK-x"]["reopens"]) == ("done", 0)


def test_put_on_a_blocked_or_waiting_ticket_names_reopen_in_its_refusal(run, capsys):
    for tid, flag, state in (("T1", [], "blocked"), ("T2", ["--human"], "waiting")):
        b(run, "add", tid, "--seat", "user")
        b(run, "take", tid, "--seat", "agent1")
        assert b(run, "block", tid, "needs input", *flag, "--seat", "agent1") == 0
        capsys.readouterr()
        assert b(run, "put", tid, "--seat", "agent1") == 1
        err = capsys.readouterr().err
        assert f"{tid} is {state}" in err and f"board reopen {tid}" in err


def github(monkeypatch, prs: dict) -> list:
    """Serve each PR to board.gh_graphql as GitHub does, two nodes a page: `prs` maps a number to
    (merged, the commit each review landed on, its files as (path, additions, deletions))."""
    calls = []

    def page(nodes: list, cursor: str | None) -> dict:
        at = int(cursor or 0)
        more = at + 2 < len(nodes)
        return {"nodes": nodes[at : at + 2], "pageInfo": {"hasNextPage": more, "endCursor": str(at + 2)}}

    def fake(variables: dict, cwd: str | None, repo: str | None) -> dict:
        calls.append(variables)
        merged, heads, files = prs[int(variables["number"])]
        reviews = [{"commit": {"oid": h}} for h in heads]
        changed = [{"path": p, "additions": a, "deletions": d} for p, a, d in files]
        pr = {"merged": merged, "reviews": page(reviews, variables.get("reviews")),
              "files": page(changed, variables.get("files"))}  # fmt: skip
        return {"data": {"repository": {"pullRequest": pr}}}

    monkeypatch.setattr(board, "gh_graphql", fake)
    return calls


def card_of(run: Path, capsys) -> dict:
    capsys.readouterr()
    assert b(run, "cards", "--json") == 0
    return json.loads(capsys.readouterr().out)


def test_a_merged_pr_is_scored_from_its_review_rounds_and_follow_ups(run, monkeypatch, capsys):
    # five reviews on three heads, over three pages; tests and lockfiles are not counted as lines
    files = [("src/x.py", 30, 10), ("tests/test_x.py", 100, 0), ("uv.lock", 500, 20)]
    github(monkeypatch, {10: (True, ["a", "a", "b", "c", "c"], files), 11: (True, ["d"], [("src/y.py", 5, 1)])})
    b(run, "add", "parent", "--seat", "user")
    b(run, "add", "the leftovers", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "take", "T2", "--seat", "agent4")
    b(run, "put", "T2", "--pr", "11", "--seat", "agent4")
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    t1 = tickets(run)["T1"]
    assert (t1["grade"], t1["reason"], t1["outcome"]["lines"]) == ("C", "3 rounds", 40)
    # agent4 is relaunched on another model; its ticket keeps the model it ran on
    data = json.loads((run / "agents.json").read_text())
    data["agents"]["agent4"]["model"] = "terra"
    (run / "agents.json").write_text(json.dumps(data))
    assert b(run, "outcome", "T2", "--followup-of", "T1", "--seat", "user") == 0
    got = tickets(run)
    assert (got["T1"]["grade"], got["T1"]["reason"]) == ("D", "3 rounds, 1 follow-up")
    assert (got["T2"]["grade"], got["T2"]["reason"]) == ("A", "1 round")
    assert b(run, "grade", "T1", "B", "--seat", "orchestrator") == 2
    assert "a letter for each part" in capsys.readouterr().err
    assert b(run, "grade", "T1", "two heads needed a rebase", "--seat", "orchestrator") == 0
    rc = card_of(run, capsys)
    seat = rc["seats"]["agent1"]
    assert (seat["merged"], seat["mean_rounds"], seat["followups"], seat["grade"]) == (1, 3, 1, "D")
    assert seat["items"] == [{"id": "T1", "grade": "D", "reason": "3 rounds, 1 follow-up"}]
    assert rc["models"]["opus"]["grade"] == "D" and rc["models"]["sol"]["grade"] == "A"
    assert "terra" not in rc["models"]
    # merged, mean rounds, follow-ups, regressions, then the grade
    assert "| 1 | 3 | 1 | 0 | D (1) |" in (run / "board.md").read_text()


def test_only_a_chief_records_an_outcome_and_only_for_a_merged_pr(run, monkeypatch, capsys):
    github(monkeypatch, {10: (False, ["a"], [("src/x.py", 1, 0)])})
    b(run, "add", "a", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "outcome", "T1", "--pr", "10", "--seat", "orchestrator") == 1  # still taken
    b(run, "put", "T1", "--seat", "agent1")
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 2  # no PR known
    assert b(run, "outcome", "T1", "--pr", "10", "--seat", "agent1") == 1  # seats do not score
    assert b(run, "outcome", "T1", "--pr", "10", "--seat", "orchestrator") == 1
    assert "not merged" in capsys.readouterr().err
    assert tickets(run)["T1"]["outcome"] is None and tickets(run)["T1"]["grade"] is None


def test_an_outcome_row_and_its_grade_name_the_same_rounds(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, [], [("src/x.py", 3, 0)])})  # no review landed on a head
    b(run, "add", "a", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert "A (1 round)" in capsys.readouterr().out
    [row] = [e for e in board.read_events(run)[0] if e["op"] == "outcome"]
    assert row["text"] == "PR 10 merged: 1 round, 3 lines" and row["rounds"] == 0  # GitHub's count stays


def test_a_regression_costs_two_points_and_opens_a_hard_audit_of_the_chain(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], [("src/x.py", 3, 0)])})
    b(run, "add", "base", "--seat", "user")
    b(run, "add", "built on it", "--needs", "T1", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "done", "T1", "--seat", "orchestrator")
    b(run, "take", "T2", "--seat", "agent4")
    b(run, "put", "T2", "--pr", "11", "--seat", "agent4")
    assert b(run, "regression", "T1", " ", "--seat", "agent4") == 2  # evidence is required
    assert b(run, "regression", "T2", "it broke", "--seat", "agent4") == 1  # T2 never merged
    assert b(run, "regression", "T1", "sign-in fails since the merge", "--seat", "agent4") == 0
    got = tickets(run)
    assert (got["T1"]["grade"], got["T1"]["reason"]) == ("C", "1 round, 1 regression")
    audit = got["T3"]
    assert audit["title"] == "Audit T1 and everything built on it (T2): sign-in fails since the merge"
    assert (audit["prio"], audit["class"], got["T2"]["held_by"]) == (0, "hard", "T3")
    assert "held by T3" in (run / "board.md").read_text()
    b(run, "take", "T3", "--seat", "agent1")
    b(run, "put", "T3", "--done", "--seat", "agent1")
    assert tickets(run)["T2"]["held_by"] is None


def test_a_bounced_or_dropped_attempt_scores_f_and_finishing_alone_earns_nothing(run, capsys):
    for title in ("handed on", "dropped and retaken", "bounced", "abandoned"):
        b(run, "add", title, "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "drop", "T1", "stuck", "--seat", "agent1")
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "put", "T1", "--seat", "agent4")
    b(run, "take", "T2", "--seat", "agent4")
    b(run, "drop", "T2", "lunch", "--seat", "agent4")
    b(run, "take", "T2", "--seat", "agent4")  # the same seat again: that drop costs nothing
    b(run, "put", "T2", "--done", "--seat", "agent4")
    b(run, "take", "T3", "--seat", "agent1")
    b(run, "put", "T3", "--seat", "agent1")
    b(run, "reopen", "T3", "the tests were never run", "--defect", "--seat", "orchestrator")
    b(run, "take", "T4", "--seat", "agent1")
    b(run, "drop", "T4", "out of ideas", "--seat", "agent1")
    rc = card_of(run, capsys)
    one, four = rc["seats"]["agent1"], rc["seats"]["agent4"]
    assert (one["graded"], one["grade"]) == (3, "F")
    assert [i["reason"] for i in one["items"]] == [
        "dropped, taken over by agent4", "reopened after put", "dropped"]  # fmt: skip
    assert (four["done"], four["graded"], four["grade"]) == (1, 0, None)


def test_backfill_scores_every_merged_pr_once_and_lists_the_rest(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a", "b"], []), 11: (True, ["c"], []), 12: (False, [], [])})
    b(run, "add", "first", "--seat", "user")
    b(run, "add", "its leftovers", "--followup-of", "T1", "--seat", "user")
    b(run, "add", "still open", "--seat", "user")
    b(run, "add", "no PR", "--seat", "user")
    for tid, seat, pr in (("T1", "agent1", "10"), ("T2", "agent4", "11"), ("T3", "agent1", "12")):
        b(run, "take", tid, "--seat", seat)
        b(run, "put", tid, "--pr", pr, "--seat", seat)
    b(run, "take", "T4", "--seat", "agent4")
    b(run, "put", "T4", "--done", "--seat", "agent4")
    assert b(run, "backfill", "--seat", "agent1") == 1
    capsys.readouterr()
    assert b(run, "backfill", "--seat", "orchestrator") == 0
    out = capsys.readouterr().out
    assert "recorded 2 outcomes" in out and "T3 (PR 12 not merged)" in out and "T4 (no PR)" in out
    got = tickets(run)
    assert got["T2"]["outcome"]["followup_of"] == "T1"
    assert (got["T1"]["grade"], got["T1"]["reason"]) == ("C", "2 rounds, 1 follow-up")
    assert b(run, "backfill", "--seat", "orchestrator") == 0
    assert "recorded 0 outcomes" in capsys.readouterr().out
    assert sum(e["op"] == "outcome" for e in board.read_events(run)[0]) == 2


def test_backfill_records_no_outcome_for_a_pr_changed_while_it_was_read(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], [])})
    b(run, "add", "first", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    read = board.pr_facts

    def moved(pr: int, cwd: str | None, repo: str | None) -> dict:
        """The seat names PR 11 while backfill is reading PR 10."""
        b(run, "note", "T1", "11 replaces 10", "--pr", "11", "--seat", "agent1")
        return read(pr, cwd, repo)

    monkeypatch.setattr(board, "pr_facts", moved)
    assert b(run, "backfill", "--seat", "orchestrator") == 0
    assert "T1 (PR changed to 11 during the read)" in capsys.readouterr().out
    assert tickets(run)["T1"]["outcome"] is None


def test_outcome_records_nothing_for_a_ticket_changed_while_it_was_read(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], [])})
    b(run, "add", "first", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    read = board.pr_facts

    def moved(pr: int, cwd: str | None, repo: str | None) -> dict:
        """The seat names PR 11 while outcome is reading PR 10."""
        b(run, "note", "T1", "11 replaces 10", "--pr", "11", "--seat", "agent1")
        return read(pr, cwd, repo)

    monkeypatch.setattr(board, "pr_facts", moved)
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 1
    assert "changed while PR 10 was read" in capsys.readouterr().err
    got = tickets(run)["T1"]
    assert (got["outcome"], got["pr"]) == (None, 11)


def test_outcome_needs_a_repo_when_the_ticket_has_no_worktree_here(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], [])})
    monkeypatch.delenv("GH_REPO")
    b(run, "add", "first", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "note", "T1", "working", "--worktree", "/gone/wt", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 2
    assert "pass --repo OWNER/NAME" in capsys.readouterr().err
    assert tickets(run)["T1"]["outcome"] is None
    assert b(run, "outcome", "T1", "--repo", "owner/repo", "--seat", "orchestrator") == 0


def test_a_follow_up_of_the_old_pr_is_not_charged_to_its_replacement(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], []), 11: (True, ["b"], [])})
    b(run, "add", "first", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "add", "PR 10's leftovers", "--followup-of", "T1", "--seat", "user")
    assert tickets(run)["T1"]["reason"] == "1 round, 1 follow-up"
    b(run, "reopen", "T1", "redo it", "--seat", "orchestrator")
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "put", "T1", "--pr", "11", "--seat", "agent4")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    t1 = tickets(run)["T1"]
    assert (t1["grade"], t1["reason"]) == ("A", "1 round")


def test_a_replacement_pr_is_backfilled_and_not_charged_the_old_prs_regression(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], []), 11: (True, ["b"], [])})
    b(run, "add", "first", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "regression", "T1", "sign-in fails since the merge", "--seat", "orchestrator")
    b(run, "reopen", "T1", "redo it", "--seat", "orchestrator")
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "put", "T1", "--pr", "11", "--seat", "agent4")
    capsys.readouterr()
    assert b(run, "backfill", "--seat", "orchestrator") == 0
    assert "recorded 1 outcome" in capsys.readouterr().out
    t1 = tickets(run)["T1"]
    assert (t1["outcome"]["pr"], t1["grade"], t1["reason"]) == (11, "A", "1 round")
    four = card_of(run, capsys)["seats"]["agent4"]
    assert (four["regressions"], four["grade"]) == (0, "A")


def test_a_regression_holds_the_new_pr_of_its_reopened_ticket(run, monkeypatch):
    github(monkeypatch, {10: (True, ["a"], [])})
    b(run, "add", "base", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "regression", "T1", "sign-in fails since the merge", "--seat", "agent4")
    assert tickets(run)["T1"]["held_by"] is None  # its merged PR has nothing left to hold
    b(run, "reopen", "T1", "redo it", "--seat", "orchestrator")
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "put", "T1", "--pr", "12", "--seat", "agent4")
    assert tickets(run)["T1"]["held_by"] == "T2"


def test_a_merged_attempt_reopened_after_put_is_graded_f_once(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], []), 11: (True, ["b"], [])})
    b(run, "add", "first", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "reopen", "T1", "it never worked", "--defect", "--seat", "orchestrator")
    one = card_of(run, capsys)["seats"]["agent1"]
    reopened = [{"id": "T1", "grade": "F", "reason": "reopened after put"}]
    assert (one["items"], one["merged"], one["grade"]) == (reopened, 0, "F")
    # the next attempt that merges is graded on its own
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "put", "T1", "--pr", "11", "--seat", "agent4")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    rc = card_of(run, capsys)
    assert rc["seats"]["agent1"]["items"] == reopened
    assert rc["seats"]["agent4"]["items"] == [{"id": "T1", "grade": "A", "reason": "1 round"}]


def test_a_question_its_seat_works_through_does_not_end_the_attempt(run, capsys):
    b(run, "add", "first", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "block", "T1", "which colour?", "--human", "--keep", "--seat", "agent1") == 0
    assert b(run, "put", "T1", "--pr", "10", "--seat", "agent1") == 0
    assert b(run, "reopen", "T1", "it never worked", "--defect", "--seat", "orchestrator") == 0
    one = card_of(run, capsys)["seats"]["agent1"]
    reopened = [{"id": "T1", "grade": "F", "reason": "reopened after put"}]
    assert (one["blocked"], one["put"], one["items"]) == (0, 1, reopened)


def test_the_pr_is_read_through_gh_in_the_repo_named_or_the_ticket_worktree(run, tmp_path, monkeypatch):
    log, reply, wt = tmp_path / "gh.log", tmp_path / "reply.json", tmp_path / "wt"
    wt.mkdir()
    pr = {"merged": True, "reviews": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}},
          "files": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}}  # fmt: skip
    reply.write_text(json.dumps({"data": {"repository": {"pullRequest": pr}}}))
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/sh\necho "${{GH_REPO:-none}}|$(pwd -P)|$*" >> {log}\ncat {reply}\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    monkeypatch.delenv("GH_REPO", raising=False)
    b(run, "add", "a", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "note", "T1", "here", "--worktree", str(wt), "--seat", "agent1")
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert b(run, "outcome", "T1", "--repo", "acme/widgets", "--seat", "orchestrator") == 0
    assert b(run, "outcome", "T1", "--repo", "not a repo", "--seat", "orchestrator") == 2
    first, second = log.read_text().splitlines()
    assert first.startswith(f"none|{wt.resolve()}|api graphql")
    assert second.startswith("acme/widgets|")
    for arg in ("-F owner={owner}", "-F name={repo}", "-F number=7"):
        assert arg in first and arg in second


ORDERS = {  # where --seat S and --run R go around the verb and its positional arguments
    "both before": lambda verb, pos, s, r: [*s, *r, verb, *pos],
    "both after": lambda verb, pos, s, r: [verb, *s, *r, *pos],
    "seat before": lambda verb, pos, s, r: [*s, verb, *r, *pos],
    "run before": lambda verb, pos, s, r: [*r, verb, *s, *pos],
    "after the positionals": lambda verb, pos, s, r: [verb, *pos, *s, *r],
}
READS = {"show": ["T1"], "cards": [], "size": ["T1"], "ready": ["3"], "comments": ["T1"]}
ACTS = {"take": ["T1"], "note": ["T1", "x"], "handoff": ["T1", "x"]}


@pytest.mark.parametrize("verb", READS)
def test_a_read_takes_seat_and_run_on_either_side_of_its_verb(verb):
    parser, s, r = board.build_parser(), ["--seat", "agent1"], ["--run", "/r"]
    got = {name: vars(parser.parse_args(order(verb, READS[verb], s, r))) for name, order in ORDERS.items()}
    assert all(ns == got["both before"] for ns in got.values()), got
    assert got["both before"]["seat"] == "agent1" and got["both before"]["run"] == "/r"


@pytest.mark.parametrize("verb", ACTS)
@pytest.mark.parametrize("order", ORDERS)
def test_an_act_takes_seat_and_run_on_either_side_of_its_verb(tmp_path, monkeypatch, verb, order):
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.delenv("TEAM_RUN", raising=False)
    monkeypatch.setenv("BOARD_LIVE", "0")
    (tmp_path / "agents.json").write_text(json.dumps(ROSTER))
    r = ["--run", str(tmp_path)]
    assert board.main([*r, "add", "first", "--seat", "user"]) == 0
    if verb != "take":
        assert board.main([*r, "take", "T1", "--seat", "agent1"]) == 0
    assert board.main(ORDERS[order](verb, ACTS[verb], ["--seat", "agent1"], r)) == 0
    assert board.read_events(tmp_path)[0][-1]["by"] == "agent1"


def test_a_flag_its_verb_does_not_take_is_refused_with_that_verbs_usage(run, capsys):
    with pytest.raises(SystemExit) as e:
        b(run, "handoff", "T1", "x", "--pr", "3")
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "board.py handoff" in err and "--pr 3" in err


def test_who_is_acting_must_be_known(run, capsys, monkeypatch):
    assert b(run, "add", "x") == 2
    assert "--seat" in capsys.readouterr().err
    assert b(run, "add", "x", "--seat", "ghost") == 2
    monkeypatch.setenv("TEAM_SEAT", "agent1")
    assert b(run, "add", "x") == 0
    assert board.read_events(run)[0][-1]["by"] == "agent1"
    assert b(run, "note", "T1", "two\nlines") == 2


def test_a_view_that_fails_to_build_appends_nothing(run, monkeypatch):
    b(run, "add", "a", "--seat", "user")
    before = (run / "tickets.jsonl").read_text()

    def boom(*a):
        raise RuntimeError("renderer broke")

    monkeypatch.setattr(board, "render_html", boom)
    with pytest.raises(RuntimeError):
        b(run, "take", "--seat", "agent1")
    assert (run / "tickets.jsonl").read_text() == before


def test_an_older_hand_written_board_is_kept(run):
    (run / "board.md").write_text("# Team board: efficient reads\n")
    b(run, "add", "a", "--seat", "user")
    assert (
        run / "board.before-tickets.md"
    ).read_text() == "# Team board: efficient reads\n"
    assert board.generated(run / "board.md")


def _take(run_dir: str, seat: str) -> int:
    return board.main(["--run", run_dir, "take", "--seat", seat])


def test_concurrent_takes_never_hand_one_ticket_to_two_seats(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    for i in range(3):
        assert board.main(["--run", str(run), "add", f"t{i}", "--seat", "user"]) == 0
    seats = [f"s{i}" for i in range(8)]  # no agents.json: any seat name goes
    with ProcessPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(_take, [str(run)] * 8, seats))
    assert sorted(codes) == [0, 0, 0, 1, 1, 1, 1, 1]
    held = [t["seat"] for t in board.fold(board.read_events(run)[0]).values()]
    assert len(set(held)) == 3 and None not in held


def test_the_views_show_cards_columns_and_quiet_seats(run, monkeypatch):
    b(run, "add", "slow page", "--seat", "user")
    b(run, "add", "later", "--needs", "T1", "--seat", "user")
    b(run, "take", "--seat", "agent1")
    monkeypatch.setenv("BOARD_QUIET_MIN", "0")
    assert b(run, "render") == 0
    md, page = (run / "board.md").read_text(), (run / "board.html").read_text()
    assert md.startswith("# Board, run run")
    assert "| agent1 | opus | T1" in md and "QUIET" in md
    assert "## Not ready yet (1)" in md and "waits on T1 (taken)" in md
    assert "<b>T1</b> slow page" in page and 'class="quiet"' in page
    assert "location.reload()" in page


def now_cell(run: Path, seat: str) -> str:
    """`seat`'s Now cell in the rendered board.md."""
    assert b(run, "render") == 0
    rows = (run / "board.md").read_text().splitlines()
    return next(r for r in rows if r.startswith(f"| {seat} |")).split("|")[3].strip()


def test_a_seat_with_a_ticket_in_review_shows_it_instead_of_free(run, monkeypatch):
    monkeypatch.setenv("BOARD_QUIET_MIN", "0")
    b(run, "add", "slow page", "--seat", "user")
    assert now_cell(run, "agent1") == "free"
    b(run, "take", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    cell = now_cell(run, "agent1")
    assert cell.startswith("T1 in review (") and cell.endswith("since update)")
    page = (run / "board.html").read_text()
    assert "<b>T1</b> slow page" in page and "in review" in page
    assert 'class="quiet"' not in page and "QUIET" not in cell  # only a taken ticket goes quiet


def test_a_ticket_whose_pr_is_recorded_as_merged_is_not_in_review(run, monkeypatch):
    github(monkeypatch, {7: (True, ["a"], [("src/x.py", 3, 1)])})
    b(run, "add", "slow page", "--seat", "user")
    b(run, "take", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    assert now_cell(run, "agent1").startswith("T1 in review")
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert tickets(run)["T1"]["state"] == "review"  # the outcome leaves its state alone
    assert now_cell(run, "agent1") == "free"


def test_a_ticket_put_back_done_is_not_in_review(run):
    b(run, "add", "slow page", "--seat", "user")
    b(run, "take", "--seat", "agent1")
    b(run, "put", "T1", "--done", "--seat", "agent1")
    assert now_cell(run, "agent1") == "free"


def test_a_taken_ticket_wins_over_one_in_review(run):
    b(run, "add", "one", "--seat", "user")
    b(run, "add", "two", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    assert now_cell(run, "agent1").startswith("T1 in review")
    b(run, "take", "T2", "--seat", "agent1")
    cell = now_cell(run, "agent1")
    assert cell.startswith("T2 (") and "in review" not in cell


def test_with_several_in_review_the_newest_note_shows(run, monkeypatch):
    clock = iter(f"2026-12-07T10:00:{i:02d}+00:00" for i in range(60))
    monkeypatch.setattr(board, "now", lambda: next(clock))
    for title in ("one", "two"):
        b(run, "add", title, "--seat", "user")
    for tid, pr in (("T1", "7"), ("T2", "8")):
        b(run, "take", tid, "--seat", "agent1")
        b(run, "put", tid, "--pr", pr, "--seat", "agent1")
    assert now_cell(run, "agent1").startswith("T2 in review")
    assert b(run, "note", "T1", "fixing a finding", "--seat", "agent1") == 0
    assert now_cell(run, "agent1").startswith("T1 in review")


EPIC_SPEC = "---\npr: {pr}\ntier: {tier}\nneeds: {needs}\nunblocks: []\nbranch: eq/{pr}\nstatus: {status}\n---\n# PR {pr}: spec {pr}\n"


def test_import_epic_makes_one_ticket_per_live_spec(run, capsys):
    epic_dir = run.parent / "epic"
    epic_dir.mkdir()
    for pr, tier, needs, status in (
        ("01", "0", "[]", "spec"),
        ("04a", "1", "[01]", "spec"),
        ("04b", "1", "[01]", "spec"),
        ("05", "2", "[04, '#2005']", "spec"),
        ("40", "none", "[]", "held"),
    ):
        (epic_dir / f"{pr}-x.md").write_text(
            EPIC_SPEC.format(pr=pr, tier=tier, needs=needs, status=status)
        )
    assert b(run, "import-epic", str(epic_dir), "--seat", "orchestrator") == 0
    assert "added 4 tickets from 5 specs" in capsys.readouterr().out
    t = tickets(run)
    assert sorted(t) == ["01", "04a", "04b", "05"]
    assert t["05"]["needs"] == ["04a", "04b"] and t["05"]["waits_on"] == ["#2005"]
    assert (t["04a"]["title"], t["04a"]["branch"], t["04a"]["prio"]) == (
        "spec 04a",
        "eq/04a",
        1,
    )
    assert (
        b(run, "import-epic", str(epic_dir), "--seat", "orchestrator") == 0
    )  # again: nothing new
    assert "added 0 tickets" in capsys.readouterr().out


def git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout


def test_recover_finds_unfinished_worktrees_and_their_last_session(
    run, tmp_path, monkeypatch, capsys
):
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "a.txt").write_text("a\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-qm", "base")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "origin", "main")
    dirty, clean, ahead = (
        tmp_path / "wt-dirty",
        tmp_path / "wt-clean",
        tmp_path / "wt-ahead",
    )
    for wt, br in ((dirty, "eq/dirty"), (clean, "eq/clean"), (ahead, "eq/ahead")):
        git(repo, "worktree", "add", "-q", "-b", br, str(wt), "origin/main")
    (dirty / "b.txt").write_text("half done\n")
    (ahead / "c.txt").write_text("c\n")
    git(ahead, "add", "c.txt")
    git(ahead, "commit", "-qm", "step one")
    projects = tmp_path / "projects" / "-repo"
    projects.mkdir(parents=True)
    lines = [{"cwd": str(repo)}, {"cwd": str(dirty / "services")}]
    (projects / "sess-1.jsonl").write_text(
        "\n".join(json.dumps(x) for x in lines) + "\n"
    )
    monkeypatch.setenv("PATH", "/usr/bin:/bin")  # no gh: PR states unknown
    assert (
        b(
            run,
            "recover",
            "--repo",
            str(repo),
            "--projects",
            str(tmp_path / "projects"),
            "--json",
        )
        == 0
    )
    rows = {Path(r["worktree"]).name: r for r in json.loads(capsys.readouterr().out)}
    assert sorted(rows) == ["wt-ahead", "wt-dirty"]
    assert rows["wt-dirty"]["dirty"] == 1 and rows["wt-ahead"]["ahead"] == 1
    assert (
        rows["wt-ahead"]["pushed"] is None and rows["wt-ahead"]["pr_state"] == "unknown"
    )
    s = rows["wt-dirty"]["session"]
    assert (
        s["id"] == "sess-1"
        and s["ended_there"]
        and s["resume"] == f"cd {repo} && claude --resume sess-1"
    )
    assert rows["wt-ahead"]["session"] is None
    # --add puts a take-over ticket per worktree, once, and none for a branch already on the board
    assert b(run, "add", "Finish the dirty one", "--seat", "orchestrator") == 0
    assert (
        b(
            run,
            "note",
            "T1",
            "started",
            "--branch",
            "eq/dirty",
            "--seat",
            "orchestrator",
        )
        == 0
    )
    for _ in range(2):
        assert (
            b(
                run,
                "recover",
                "--repo",
                str(repo),
                "--projects",
                str(tmp_path / "projects"),
                "--add",
                "--seat",
                "orchestrator",
            )
            == 0
        )
    t = tickets(run)
    assert sorted(x["title"] for x in t.values()) == [
        "Finish the dirty one",
        "Take over eq/ahead",
    ]
    assert t["T2"]["prio"] == 0 and t["T2"]["worktree"]


def test_an_outside_pr_need_is_taken_only_by_name(run, capsys):
    epic_dir = run.parent / "epic"
    epic_dir.mkdir()
    for pr, tier, needs, status in (
        ("01", "0", "['#2005']", "spec"),
        ("02", "1", "[]", "spec"),
        ("40", "none", "[]", "held"),
        ("41", "2", "[40]", "spec"),
    ):
        (epic_dir / f"{pr}-x.md").write_text(
            EPIC_SPEC.format(pr=pr, tier=tier, needs=needs, status=status)
        )
    assert b(run, "import-epic", str(epic_dir), "--seat", "orchestrator") == 0
    assert "warning: 41 needs 40, which is held" in capsys.readouterr().out
    assert (
        b(run, "take", "--seat", "agent1") == 0
    )  # 01 is first by prio but waits on #2005
    assert "agent1 took 02" in capsys.readouterr().out
    assert (
        b(run, "take", "01", "--seat", "agent4") == 1
    )  # not until someone checked #2005
    assert "needs outside PR #2005" in capsys.readouterr().err
    assert tickets(run)["01"]["state"] == "open"
    assert b(run, "take", "01", "--outside-merged", "--seat", "agent4") == 0
    assert "#2005: confirmed merged by agent4" in capsys.readouterr().out
    md = (run / "board.md").read_text()
    assert (
        "01" not in md.split("## Ready to take")[1].split("##")[0]
    )  # never shown as ready


def test_seat_goes_before_or_after_the_subcommand(run):
    assert board.main(["--run", str(run), "--seat", "agent1", "add", "x"]) == 0
    assert board.main(["--run", str(run), "--seat", "agent1", "take"]) == 0
    assert tickets(run)["T1"]["seat"] == "agent1"


def test_a_torn_last_line_never_swallows_the_next_event(run, capsys):
    b(run, "add", "first", "--seat", "user")
    with (run / "tickets.jsonl").open("a") as f:
        f.write('{"ts": "2026-11-18T00:00:00Z", "by": "da')  # a writer died mid-line
    assert b(run, "add", "second", "--seat", "user") == 0
    events, bad = board.read_events(run)
    assert [e["title"] for e in events if e["op"] == "add"] == ["first", "second"]
    assert bad == 1


def test_a_view_that_fails_to_write_keeps_the_event_and_says_render(
    run, monkeypatch, capsys
):
    real = board.write_atomic

    def failing(path, text):
        if path.name == "board.html":
            raise OSError(28, "No space left on device")
        real(path, text)

    monkeypatch.setattr(board, "write_atomic", failing)
    assert b(run, "add", "x", "--seat", "user") == 0
    assert "run `board.py render`, do not repeat" in capsys.readouterr().err
    assert list(tickets(run)) == ["T1"]


def test_render_keeps_a_hand_written_board(run):
    (run / "board.md").write_text("# Team board: efficient reads\n")
    assert b(run, "render") == 0
    assert (
        run / "board.before-tickets.md"
    ).read_text() == "# Team board: efficient reads\n"


def test_a_session_cwd_with_an_escaped_quote_is_decoded(tmp_path):
    p = tmp_path / "projects" / "-x"
    p.mkdir(parents=True)
    (p / "s1.jsonl").write_text(json.dumps({"cwd": '/w/a "q" b'}) + "\n")
    (s,) = board.session_cwds(tmp_path / "projects", None)
    assert s["first"] == '/w/a "q" b'


def test_an_old_merged_pr_does_not_hide_new_commits(run, tmp_path, monkeypatch, capsys):
    origin, repo, wt = tmp_path / "origin.git", tmp_path / "repo", tmp_path / "wt"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "a.txt").write_text("a\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-qm", "base")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "origin", "main")
    git(repo, "worktree", "add", "-q", "-b", "eq/reused", str(wt), "origin/main")
    (wt / "b.txt").write_text("b\n")
    git(wt, "add", "b.txt")
    git(wt, "commit", "-qm", "first PR")
    merged_head = git(wt, "rev-parse", "HEAD").strip()
    pr = {
        "number": 7,
        "state": "MERGED",
        "headRefName": "eq/reused",
        "headRefOid": merged_head,
    }
    monkeypatch.setattr(board, "pr_states", lambda repo: {"eq/reused": pr})
    argv = (
        "recover",
        "--repo",
        str(repo),
        "--projects",
        str(tmp_path / "none"),
        "--json",
    )
    assert b(run, *argv) == 0
    assert (
        json.loads(capsys.readouterr().out) == []
    )  # HEAD is the merged PR's head: settled
    (wt / "c.txt").write_text("c\n")
    git(wt, "add", "c.txt")
    git(wt, "commit", "-qm", "new work on the reused branch")
    assert b(run, *argv) == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert (row["branch"], row["ahead"], row["pr_state"]) == ("eq/reused", 2, "merged")


def test_recover_refuses_a_base_that_is_not_a_ref(run, tmp_path, capsys):
    repo = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "master", str(repo))
    (repo / "a.txt").write_text("a\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-qm", "base")
    assert (
        b(run, "recover", "--repo", str(repo), "--projects", str(tmp_path / "none"))
        == 2
    )
    assert "--base 'origin/main' is not a ref" in capsys.readouterr().err


def fake_session(sid: str, label: str, tabs: dict[str, str], server: str = "") -> dict:
    """A session for the fake rex: one window per tab, labelled, holding that block."""
    return {
        "session_id": sid,
        "label": label,
        "server": server,
        "cwd": "/",
        "windows": [
            {
                "window_id": f"window:{sid}-{i}",
                "label": tab,
                "blocks": [{"block_id": blk, "cwd": "/", "input": "", "lines": [], "command": []}],
            }
            for i, (tab, blk) in enumerate(tabs.items())
        ],
    }


def live(run, monkeypatch, tabs, label="Mac Orchestra", sid=SID, server="", others=()):
    """A fake rex whose session has these terminal tabs ({label: block}) and a board tab, beside
    `others` (more fake_session dicts). Returns the fake's state folder."""
    rex = rexstub.install(monkeypatch, run.parent / "rex")
    team = fake_session(sid, label, {**tabs, "board": "block:0000-99"}, server)
    rexstub.save(rex, {"next": 1000, "sessions": [team, *others]})
    monkeypatch.setenv("BOARD_LIVE", "1")
    return rex


def test_the_board_lists_the_tabs_that_are_open_and_flags_a_seat_that_left(
    run, monkeypatch, capsys
):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    assert b(run, "add", "one", "--seat", "user") == 0
    assert b(run, "take", "--seat", "agent4") == 0
    capsys.readouterr()
    # agent4's tab is closed and a deepseek tab was opened by hand; the board tab is no seat
    live(
        run,
        monkeypatch,
        {"orchestrator": "block:0000-1", "agent1": "block:0000-2", "deepseek": "block:0000-7"},
    )
    assert b(run, "show") == 0
    out = capsys.readouterr().out
    assert "Seats are the 3 tabs open now. Gone (tab closed): agent4." in out
    assert "| deepseek |" in out and "| board |" not in out
    assert "| agent4 | sol | T1 (0m since update) · SEAT GONE |" in out
    assert "agent4 (SEAT GONE: its tab is closed)" in out
    assert b(run, "render") == 0
    assert "tab closed" in (run / "board.html").read_text()


def test_a_run_whose_session_is_not_here_falls_back_to_the_roster(
    run, monkeypatch, capsys
):
    live(run, monkeypatch, {"x": "block:0000-1"}, label="Some other team", sid="session:0000-other")
    assert b(run, "show") == 0
    out = capsys.readouterr().out
    assert "the open tabs could not be read" in out and "| agent4 | sol |" in out
    assert "SEAT GONE" not in out


def test_watch_brings_the_roster_in_step_with_the_tabs(run, monkeypatch, capsys):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    lineup = {
        "agents": {
            "agent9": {
                "cli": "pi",
                "model": "deepseek-flash",
                "model_window": "deepseek",
                "command": "pi",
            }
        }
    }
    (run / "lineup.json").write_text(json.dumps(lineup))
    # the session was made again under its label (a new id, new blocks), agent4 is closed and
    # deepseek is new
    live(
        run,
        monkeypatch,
        {
            "orchestrator": "block:0000-11",
            "agent1": "block:0000-12",
            "deepseek": "block:0000-13",
        },
        sid="session:0000-again",
    )
    assert b(run, "watch", "--once") == 0
    out = capsys.readouterr().out
    assert "agent4: tab closed, left the roster" in out
    assert "deepseek: new tab, joined the roster as deepseek-flash" in out
    agents = json.loads((run / "agents.json").read_text())["agents"]
    assert set(agents) == {"orchestrator", "agent1", "deepseek"}
    assert (
        agents["agent1"]["block"] == "block:0000-12"
        and agents["agent1"]["model"] == "opus"
    )
    assert agents["deepseek"]["command"] == "pi"
    assert len(list(run.glob("agents.2*.json"))) == 1  # the old roster is kept
    assert "Seats are the 3 tabs open now." in (run / "board.md").read_text()
    assert b(run, "watch", "--once") == 0  # nothing changed: the roster is left alone
    assert len(list(run.glob("agents.2*.json"))) == 1


def test_a_tab_renamed_by_hand_is_still_its_seat(run, monkeypatch, capsys):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    assert b(run, "add", "one", "--seat", "user") == 0
    assert b(run, "take", "--seat", "agent4") == 0
    # agent4's tab was relabelled sol in Rex (its block keeps its id); nobody edited agents.json
    live(
        run,
        monkeypatch,
        {"orchestrator": "block:0000-1", "sol": "block:0000-3", "agent1": "block:0000-2"},
    )
    assert b(run, "watch", "--once") == 0
    capsys.readouterr()
    agents = json.loads((run / "agents.json").read_text())["agents"]
    assert set(agents) == {
        "orchestrator",
        "agent1",
        "agent4",
    }  # kept, and no `sol` seat added
    assert agents["agent4"]["model"] == "sol" and not list(run.glob("agents.2*.json"))
    assert (
        b(run, "note", "T1", "still here", "--seat", "agent4") == 0
    )  # its seat name still works
    assert b(run, "show") == 0
    out = capsys.readouterr().out
    assert "in tab sol" in out and "SEAT GONE" not in out
    rows = [
        line.split("|")[1].strip() for line in out.splitlines() if line.startswith("| ")
    ]
    assert rows[1:4] == [
        "orchestrator",
        "agent4",
        "agent1",
    ]  # one row, in the tab's place
    assert "sol" not in rows[:4]


def test_an_entry_edited_to_a_new_tab_name_shows_both_names_when_both_have_tickets(
    run, monkeypatch, capsys
):
    data = json.loads(json.dumps(ROSTER))
    data["agents"]["agent4"]["tab_title"] = "sol"
    (run / "agents.json").write_text(json.dumps(data))
    ts = "2026-11-20T00:0%d:00+00:00"
    (run / "tickets.jsonl").write_text(
        "".join(
            json.dumps(e) + "\n"
            for e in (
                {"op": "add", "id": "T1", "title": "one", "by": "user", "ts": ts % 0},
                {
                    "op": "take",
                    "id": "T1",
                    "by": "agent4",
                    "model": "sol",
                    "ts": ts % 1,
                },
                {"op": "add", "id": "T2", "title": "two", "by": "user", "ts": ts % 2},
                {"op": "take", "id": "T2", "by": "sol", "model": "sol", "ts": ts % 3},
            )
        )
    )
    live(
        run,
        monkeypatch,
        {"orchestrator": "block:0000-1", "agent1": "block:0000-2", "sol": "block:0000-3"},
    )
    assert b(run, "show") == 0
    out = capsys.readouterr().out
    assert "| sol | sol | T2" in out and "| agent4 | sol | T1" in out
    assert "in tab sol" in out and "SEAT GONE" not in out


def test_watch_rebuilds_when_tabs_are_reordered_and_survives_a_failed_write(
    run, monkeypatch, capsys
):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    live(
        run,
        monkeypatch,
        {"agent4": "block:0000-3", "orchestrator": "block:0000-1", "agent1": "block:0000-2"},
    )
    wrote, real = [], board.write_views

    def flaky(r, md, page):
        wrote.append(md)
        if len(wrote) == 1:
            raise OSError("disk full")
        real(r, md, page)

    monkeypatch.setattr(board, "write_views", flaky)
    monkeypatch.setattr(board.time, "sleep", lambda _s: None)
    polls = iter([True, True, True, False])
    monkeypatch.setattr(
        type(run), "is_dir", lambda self: next(polls) if self == run else True
    )
    assert b(run, "watch", "--every", "0") == 0
    assert (
        "watch: " in capsys.readouterr().err and len(wrote) == 2
    )  # retried, then quiet
    md = (run / "board.md").read_text()
    assert md.index("| agent4 |") < md.index(
        "| orchestrator |"
    )  # the session's tab order


def test_the_html_board_says_when_the_tabs_could_not_be_read(run, monkeypatch):
    live(run, monkeypatch, {"x": "block:0000-1"}, label="Some other team", sid="session:0000-other")
    assert b(run, "render") == 0
    assert "the open tabs could not be read" in (run / "board.html").read_text()


def test_a_new_tab_takes_its_model_from_a_lineup_written_as_a_list(
    run, monkeypatch, capsys
):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    lineup = {
        "agents": [
            {
                "tab_title": "agent9",
                "cli": "pi",
                "model": "deepseek-flash",
                "command": "pi",
            }
        ]
    }
    (run / "lineup.json").write_text(json.dumps(lineup))
    live(
        run,
        monkeypatch,
        {
            "orchestrator": "block:0000-1",
            "agent1": "block:0000-2",
            "agent4": "block:0000-3",
            "agent9": "block:0000-9",
        },
    )
    assert b(run, "watch", "--once") == 0
    assert (
        json.loads((run / "agents.json").read_text())["agents"]["agent9"]["model"]
        == "deepseek-flash"
    )


def test_watch_leaves_a_hand_written_board_alone(run, monkeypatch, capsys):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    (run / "board.md").write_text("# My own board\n")
    live(run, monkeypatch, {"orchestrator": "block:0000-1", "agent1": "block:0000-2"})
    assert b(run, "watch", "--once") == 0
    assert (run / "board.md").read_text() == "# My own board\n"
    assert not (run / "board.html").exists()
    assert (
        "agent4" not in json.loads((run / "agents.json").read_text())["agents"]
    )  # roster still synced


def test_a_closed_session_leaves_the_roster_alone(run, monkeypatch, capsys):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    before = (run / "agents.json").read_text()
    # the team's session is closed; another session is open, even holding a recorded block id
    live(
        run, monkeypatch, {"notes": "block:0000-1", "shell": "block:0000-2"},
        label="Scratch", sid="session:0000-other",
    )
    assert b(run, "watch", "--once") == 0
    assert (run / "agents.json").read_text() == before
    assert "the open tabs could not be read" in (run / "board.md").read_text()


def test_two_sessions_with_the_teams_label_are_not_guessed_between(run, monkeypatch):
    data = {**ROSTER, "session": "session:0000-gone"}  # its id is gone, its label is shared
    (run / "agents.json").write_text(json.dumps(data))
    twin = fake_session("session:0000-twin", "Mac Orchestra", {"agent1": "block:0000-8"})
    live(run, monkeypatch, {"orchestrator": "block:0000-1"}, sid="session:0000-new", others=[twin])
    assert board.live_tabs(run) is None


def test_the_recorded_session_id_wins_over_a_session_of_the_same_label(run, monkeypatch):
    twin = fake_session("session:0000-twin", "Mac Orchestra", {"agent1": "block:0000-8"})
    live(run, monkeypatch, {"orchestrator": "block:0000-7"}, others=[twin])
    assert board.live_tabs(run) == {"orchestrator": "block:0000-7"}


def test_a_roster_without_a_session_finds_the_one_holding_its_blocks(run, monkeypatch):
    data = {k: v for k, v in ROSTER.items() if k not in ("session", "workspace")}
    (run / "agents.json").write_text(json.dumps(data))
    other = fake_session("session:0000-other", "Scratch", {"notes": "block:0000-50"})
    live(run, monkeypatch, {"orchestrator": "block:0000-1", "agent1": "block:0000-2"},
         label="renamed", others=[other])
    assert board.live_tabs(run) == {"orchestrator": "block:0000-1", "agent1": "block:0000-2"}


def test_the_board_tab_is_never_a_seat_by_label_or_by_its_block(run, monkeypatch):
    data = {**ROSTER, "board_block": "block:0000-5"}
    (run / "agents.json").write_text(json.dumps(data))
    live(run, monkeypatch, {"orchestrator": "block:0000-1", "board view": "block:0000-5"})
    assert board.live_tabs(run) == {"orchestrator": "block:0000-1"}


def test_a_rex_failure_falls_back_to_the_roster(run, monkeypatch, capsys):
    (run / "agents.json").write_text(json.dumps(ROSTER))
    live(run, monkeypatch, {"orchestrator": "block:0000-1"})
    monkeypatch.setenv("TEAM_REX", str(run.parent / "no-such-rex"))
    assert board.live_tabs(run) is None
    assert b(run, "show") == 0
    out = capsys.readouterr().out
    assert "the open tabs could not be read" in out and "SEAT GONE" not in out


def test_a_session_on_another_host_is_read_from_that_host(run, monkeypatch):
    data = {**ROSTER, "rex_server": "studio"}
    (run / "agents.json").write_text(json.dumps(data))
    local = fake_session(SID, "Mac Orchestra", {"x": "block:0000-60"})  # this Mac's server
    rex = live(run, monkeypatch, {"orchestrator": "block:0000-1"}, server="studio", others=[local])
    assert board.live_tabs(run) == {"orchestrator": "block:0000-1"}
    assert {tuple(c[:2]) for c in rexstub.calls(rex)} == {("-S", "studio")}


LANES = {
    "run": "11-27-26-lanes",
    "transport": "rex",
    "session": "session:0000-lanes",
    "rex_server": "studio",
    "lanes_workspace": "Studio Lanes",
    "agents": {
        "watch": {"tab_title": "watch", "block": "block:0000-30", "model": "opus", "command": "claude"},
        "lane1": {"tab_title": "lane1", "block": "block:0000-31", "model": "sonnet", "command": "claude"},
        "lane2": {"tab_title": "lane2", "block": "block:0000-32", "model": "sol", "command": "codex"},
    },
}  # fmt: skip


def test_issue_lanes_keep_their_roster_and_show_a_closed_lane_as_gone(run, monkeypatch, capsys):
    (run / "agents.json").write_text(json.dumps(LANES))
    assert b(run, "add", "one", "--seat", "user") == 0
    assert b(run, "take", "--seat", "lane2") == 0
    capsys.readouterr()
    before = (run / "agents.json").read_text()
    # lane2's window is closed; the lanes session also has its board terminal and a new lane3
    live(
        run, monkeypatch,
        {"watch": "block:0000-30", "lane1": "block:0000-31", "lane3": "block:0000-33"},
        label="rexdev-lanes", sid="session:0000-lanes", server="studio",
    )
    assert board.live_tabs(run) == {
        "watch": "block:0000-30", "lane1": "block:0000-31", "lane3": "block:0000-33",
    }
    assert b(run, "watch", "--once") == 0
    assert (run / "agents.json").read_text() == before  # lanes_up owns this roster
    assert not list(run.glob("agents.2*.json"))
    assert b(run, "show") == 0
    out = capsys.readouterr().out
    assert "| lane2 | sol | T1 (0m since update) · SEAT GONE |" in out
    assert "| board |" not in out


def test_tmux_seats_are_live_by_pane_id_or_session_name(run, monkeypatch, tmp_path):
    """The server records pane ids (%N) as tmux_target, issue lanes session names: both count as live, and a
    seat whose pane and session are both gone does not."""
    fake = tmp_path / "tmux"
    fake.write_text(
        "#!/bin/sh\n"
        'case "$*" in *list-panes*) printf "orchestrator\\t%%0\\nagent1\\t%%7\\nlane-a\\t%%9\\n" ;; esac\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("LANES_TMUX", str(fake))
    monkeypatch.setenv("BOARD_LIVE", "1")
    (run / "agents.json").write_text(json.dumps({
        "transport": "tmux", "tmux_socket": "default",
        "agents": {
            "orchestrator": {"tab_title": "orchestrator", "tmux_target": "%0"},
            "agent1": {"tab_title": "agent1", "tmux_target": "%3"},
            "agent4": {"tab_title": "agent4", "tmux_target": "%4"},
            "lane": {"tab_title": "lane", "tmux_target": "lane-a"},
        },
    }))
    assert board.live_tabs(run) == {"orchestrator": "%0", "agent1": "%3", "lane": "lane-a"}


def test_a_tmux_run_is_over_once_its_sessions_are_another_runs(run, monkeypatch, tmp_path):
    """The server marks a session with its run; issue lanes record when they made theirs."""
    fake = tmp_path / "tmux"
    monkeypatch.setenv("LANES_TMUX", str(fake))
    monkeypatch.setenv("BOARD_LIVE", "1")
    (run / "agents.json").write_text(json.dumps({
        "transport": "tmux", "tmux_socket": "default",
        "agents": {
            "agent1": {"tab_title": "agent1", "tmux_target": "%1"},
            "lane": {"tab_title": "lane", "tmux_target": "lane", "tmux_session_created": "100"},
        },
    }))

    def reading(*rows: str):
        fake.write_text("#!/bin/sh\ncat <<'END'\n" + "\n".join(rows) + "\nEND\n")
        fake.chmod(0o755)
        tabs, over = board.live_reading(run)
        return sorted(tabs), over

    ours, theirs = f"agent1\t%1\t50\t{run}", "agent1\t%1\t50\t/another/run"
    assert reading(ours, "lane\t%2\t100\t") == (["agent1", "lane"], False)
    assert reading(ours, "lane\t%2\t200\t") == (["agent1"], False)
    assert reading(theirs, "lane\t%2\t200\t") == ([], True)
    assert reading("other\t%9\t50\t") == ([], False)  # closed, and may be started again


def test_a_second_teams_seat_is_not_live_by_the_first_teams_session(run, monkeypatch, tmp_path):
    """Two teams on one server: b-agent1 closed while the first team's agent1 still runs. The
    second team's seat records its own session, so the first team's does not keep it live."""
    fake = tmp_path / "tmux"
    fake.write_text(
        "#!/bin/sh\n"
        'case "$*" in *list-panes*) printf "agent1\\t%%1\\nb-agent2\\t%%8\\n" ;; esac\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("LANES_TMUX", str(fake))
    monkeypatch.setenv("BOARD_LIVE", "1")
    (run / "agents.json").write_text(json.dumps({
        "transport": "tmux", "tmux_socket": "default",
        "agents": {
            "agent1": {"tab_title": "agent1", "tmux_target": "%5", "tmux_session": "b-agent1"},
            "agent2": {"tab_title": "agent2", "tmux_target": "%6", "tmux_session": "b-agent2"},
        },
    }))
    assert board.live_tabs(run) == {"agent2": "%6"}  # agent2 restarted in its own session


# ---------------------------------------------------------------------------------- comments


@pytest.fixture
def prun(monkeypatch, fake_pg):
    """A run on a team's record, with the test roster and tickets T1 and T2."""
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.delenv("TEAM_RUN", raising=False)
    monkeypatch.setenv("BOARD_LIVE", "0")
    r = fake_pg("prun", ROSTER)
    assert b(r, "add", "first", "--seat", "user") == 0
    assert b(r, "add", "second", "--seat", "user") == 0
    return r


@pytest.mark.parametrize(
    "text, result",
    [
        ("", "empty"),
        ("  \n ", "empty"),
        ("x" * 2001, "2000"),
        ("a\x07b", "control"),
        ("line1\r\nline2\rline3", "line1\nline2\nline3"),
        ("  tab\there  ", "tab\there"),
    ],
)
def test_comment_rules(text, result):
    if result in ("empty", "2000", "control"):
        with pytest.raises(board.BoardError, match=result):
            board.clean_comment(text)
    else:
        assert board.clean_comment(text) == result


def test_a_comment_is_saved_and_read_back(prun, capsys):
    assert b(prun, "--seat", "user", "comment", "T1", "Use the newest-first sort") == 0
    capsys.readouterr()
    assert b(prun, "comments", "T1") == 0
    out = capsys.readouterr().out
    assert "user: Use the newest-first sort" in out
    assert b(prun, "comments", "T1", "--json") == 0
    got = json.loads(capsys.readouterr().out)
    assert [(c["by"], c["body"]) for c in got] == [("user", "Use the newest-first sort")]


def test_a_comment_from_stdin_keeps_its_lines(prun, monkeypatch, capsys):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("a\nb\n"))
    assert b(prun, "--seat", "agent1", "comment", "T2", "-") == 0
    capsys.readouterr()
    assert b(prun, "comments", "T2", "--json") == 0
    assert [c["body"] for c in json.loads(capsys.readouterr().out)] == ["a\nb"]


def test_a_comment_on_a_missing_ticket_is_refused(prun, capsys):
    import store

    assert b(prun, "--seat", "user", "comment", "T9", "hello") == 2
    assert "no ticket 'T9'" in capsys.readouterr().err
    assert store.store_for(prun).comments() == []


def test_a_comment_on_a_file_run_says_it_needs_postgres(run, capsys):
    b(run, "add", "one", "--seat", "user")
    assert b(run, "--seat", "user", "comment", "T1", "hello") == 2
    assert "comments need the Postgres record" in capsys.readouterr().err


def recorded(run: Path, *events: dict) -> None:
    """Events appended as board.change appends them, without its views (a test of what is read)."""
    import store

    store.store_for(run).append_events(list(events))


def first_message() -> dict:
    return board.event("orchestrator", "started", board.NO_TICKET, text="first message from its person")


def scripts_only(run: Path) -> None:
    """What the run's scripts record before anyone has spoken, in the shapes they record it."""
    recorded(
        run,
        board.event("pr-queue", "clear", board.NO_TICKET, pr=70, head="a" * 40, state="clean", open=[], key="k1", text="PR 70: clean", repo="owner/repo"),
        board.event("pr-queue", "pinged", board.NO_TICKET, pr=70, key="k1", text="PR 70 is clean"),
        board.event("minder", "down", board.NO_TICKET, for_seat="agent1", text="agent1's model keeps failing: 529"),
        board.event("checker", "check", board.NO_TICKET, for_seat="agent1", session="s1", to=10, text="checked: 0 mistakes"),
    )  # fmt: skip


@pytest.mark.parametrize("speaks", ["started", "a seat's change", "a comment"])
def test_orchestrator_started_false_on_carried_board_and_helper_events(monkeypatch, fake_pg, speaks):
    """A carried board woke a lane's orchestrator before its person had said a word (2026-12-17): an
    earlier run's rows and this run's scripts' rows start nothing; the first word to it does."""
    import store

    monkeypatch.setenv("BOARD_LIVE", "0")

    old = fake_pg("old", ROSTER)
    assert b(old, "add", "carried", "--seat", "orchestrator") == 0
    recorded(old, first_message())
    store.store_for(old).append_comment("T1", "user", "from the earlier run")
    run = fake_pg("now", ROSTER)
    scripts_only(run)
    assert not board.orchestrator_started(run)
    if speaks == "started":
        recorded(run, first_message())
    elif speaks == "a seat's change":
        assert b(run, "add", "new work", "--seat", "orchestrator") == 0
    else:
        assert b(run, "--seat", "user", "comment", "T1", "start with this one") == 0
    assert board.orchestrator_started(run)
    assert board.orchestrator_started(run, board.read_events(run)[0])
    assert board.orchestrator_started(run, []) == (speaks == "a comment")  # the events given are the ones read


def test_a_file_run_starts_with_a_seats_change_not_its_scripts(run):
    scripts_only(run)
    assert not board.orchestrator_started(run)
    assert b(run, "add", "one", "--seat", "orchestrator") == 0
    assert board.orchestrator_started(run)


def test_a_seat_not_in_the_roster_cannot_comment(prun, capsys):
    assert b(prun, "--seat", "agent9", "comment", "T1", "hello") == 2
    assert "is not in the run's roster" in capsys.readouterr().err


def test_take_shows_the_tickets_comments(prun, capsys):
    b(prun, "--seat", "user", "comment", "T1", "Read the spec's last section\nthen start")
    capsys.readouterr()
    assert b(prun, "take", "T1", "--seat", "agent1") == 0
    out = capsys.readouterr().out
    assert "  comments:" in out
    assert "user: Read the spec's last section\n      then start" in out


def test_take_names_where_older_comments_are(prun, capsys):
    for i in range(12):
        b(prun, "--seat", "user", "comment", "T1", f"note {i}")
    capsys.readouterr()
    assert b(prun, "take", "T1", "--seat", "agent1") == 0
    out = capsys.readouterr().out
    assert "note 1\n" not in out and "note 2" in out and "note 11" in out
    assert "(2 earlier: board.py comments T1)" in out


@pytest.mark.parametrize(
    "state, seat, owner, expected",
    [
        ("taken", "agent3", None, "agent3"),
        ("review", None, "agent2", "agent2"),
        ("open", None, "agent2", "orchestrator"),
        ("blocked", None, "agent2", "orchestrator"),
        ("waiting", None, "agent2", "orchestrator"),
        ("done", None, "agent2", "orchestrator"),
        ("taken", "agent9", None, "orchestrator"),  # not in the roster
    ],
)
def test_recipient(state, seat, owner, expected):
    t = {"state": state, "seat": seat, "owner": owner}
    assert board.recipient(t, ["orchestrator", "agent2", "agent3"]) == expected


def test_show_counts_comments(prun, capsys):
    b(prun, "--seat", "user", "comment", "T1", "one")
    b(prun, "--seat", "agent1", "comment", "T1", "two")
    b(prun, "--seat", "user", "comment", "T2", "three")
    capsys.readouterr()
    assert b(prun, "show") == 0
    lines = capsys.readouterr().out.splitlines()
    assert any("**T1** first" in ln and ln.endswith("· 2 comments") for ln in lines)
    assert any("**T2** second" in ln and ln.endswith("· 1 comment") for ln in lines)
    assert any("the record is Postgres" in ln for ln in lines)


def test_watch_keeps_a_postgres_runs_seats_in_step(monkeypatch, fake_pg, capsys):
    import store

    monkeypatch.delenv("TEAM_SEAT", raising=False)
    r = fake_pg("prun", ROSTER)
    live(r, monkeypatch, {"orchestrator": "block:0000-11", "agent1": "block:0000-12"})
    assert b(r, "watch", "--once") == 0
    assert "agent4: tab closed, left the roster" in capsys.readouterr().out
    agents = store.store_for(r).roster_data()["agents"]
    assert set(agents) == {"orchestrator", "agent1"}
    assert agents["agent1"]["block"] == "block:0000-12"
    assert not list(r.glob("agents*.json"))


def test_watch_outlives_a_postgres_outage(monkeypatch, fake_pg, capsys):
    import pg
    import store

    monkeypatch.delenv("TEAM_SEAT", raising=False)
    r = fake_pg("prun", ROSTER)
    live(r, monkeypatch, {"orchestrator": "block:0000-11", "agent1": "block:0000-12"})
    calls, real = [], board.sync_roster

    def flaky(run, tabs):
        calls.append(run)
        if len(calls) == 1:
            raise pg.PgError("could not connect to server")  # Postgres restarting
        return real(run, tabs)

    monkeypatch.setattr(board, "sync_roster", flaky)
    monkeypatch.setattr(board.time, "sleep", lambda _s: None)
    polls = iter([True, True, True, False])
    monkeypatch.setattr(type(r), "is_dir", lambda self: next(polls) if self == r else True)
    assert b(r, "watch", "--every", "0") == 0
    assert "watch: could not connect to server" in capsys.readouterr().err and len(calls) == 2
    assert set(store.store_for(r).roster_data()["agents"]) == {"orchestrator", "agent1"}


def test_watch_outlives_a_postgres_outage_at_the_roster_read(monkeypatch, fake_pg, capsys):
    import pg
    import store

    monkeypatch.delenv("TEAM_SEAT", raising=False)
    r = fake_pg("prun", ROSTER)
    live(r, monkeypatch, {"orchestrator": "block:0000-11", "agent1": "block:0000-12"})
    calls, real = [], board.roster_file

    def flaky(run):
        calls.append(run)
        if len(calls) == 1:  # the first read of the first poll: live_tabs asks for the roster
            raise pg.PgError("could not connect to server")
        return real(run)

    monkeypatch.setattr(board, "roster_file", flaky)
    slept: list[float] = []
    monkeypatch.setattr(board.time, "sleep", slept.append)
    # two polls: the one Postgres refused, then one that syncs; the run "goes" after the second
    monkeypatch.setattr(type(r), "is_dir", lambda self: len(slept) < 2 if self == r else True)
    assert b(r, "watch", "--every", "0") == 0
    assert "watch: could not connect to server" in capsys.readouterr().err
    assert set(store.store_for(r).roster_data()["agents"]) == {"orchestrator", "agent1"}


def page(run: Path, **kw) -> str:
    return board.views(run, board.read_events(run)[0], **kw)[1]


def test_needs_attention_is_last_and_counts_its_rows(run):
    for n in range(7):
        b(run, "add", f"t{n}", "--seat", "user")
        b(run, "take", f"T{n + 1}", "--seat", "agent1")
        b(run, "block", f"T{n + 1}", "needs a ruling", "--human", "--seat", "agent1")
    html = page(run)
    assert "<h2>Needs attention <span>7</span></h2>" in html
    assert html.index("<h2>Report cards") < html.index("<h2>Activity") < html.index("<h2>Needs attention")
    box = html[html.index('<ul class="alerts" id="alerts">') :]
    assert box[: box.index("</ul>")].count("<li ") == 7


def test_the_file_view_has_no_comment_box(run):
    b(run, "add", "one", "--seat", "user")
    html = page(run)
    assert "<form" not in html and 'id="t-T1"' in html and "record: tickets.jsonl" in html


def test_the_server_view_has_a_box_on_every_ticket(prun):
    html = page(prun, server=True)
    assert html.count('action="/comment"') == 2 and html.count('method="post"') == 2
    assert 'name="id" value="T1"' in html and 'name="id" value="T2"' in html
    assert '<textarea name="text" maxlength="2000" required' in html
    assert "record: Postgres" in html


def test_a_comment_is_escaped_and_keeps_its_line_breaks(prun):
    b(prun, "--seat", "user", "comment", "T1", "<script>alert(1)</script>\nsecond")
    html = page(prun, server=True)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;\nsecond" in html
    assert "<script>alert" not in html
    assert ".cm-body{white-space:pre-wrap" in html


def test_the_summary_counts_comments(prun):
    b(prun, "--seat", "user", "comment", "T1", "one")
    b(prun, "--seat", "agent1", "comment", "T1", "two")
    html = page(prun, server=True)
    t1 = html[html.index('id="t-T1"') : html.index('id="t-T2"')]
    t2 = html[html.index('id="t-T2"') :]
    assert "<summary>2 comments</summary>" in t1
    assert "<summary>add a comment</summary>" in t2.split("</details>")[0]


def test_a_notice_is_shown_once_escaped(prun):
    html = page(prun, server=True, notice="saved <b>")
    assert html.count("saved &lt;b&gt;") == 1 and "saved <b>" not in html
    assert 'class="notice"' not in page(prun, server=True)


def test_after_a_post_the_page_opens_that_tickets_comments(prun):
    # the 303 lands on /?said=...#t-ID; the new comment is in that card's folded list
    html = page(prun, server=True)
    script = html[html.index("<script>") :]
    opens = "const cm=at.querySelector('details.cm');if(cm)cm.open=true;"
    assert opens in script
    assert script.index(opens) < script.index("history.replaceState")  # before the hash is gone


def test_the_page_waits_to_reload_while_a_comment_is_being_written(prun, run):
    html = page(prun, server=True)
    script = html[html.index("<script>") :]
    assert "function busy()" in script and "details.cm[open]" in script
    assert "document.activeElement" in script and "t.value.trim()" in script
    # the copy it draws from is dropped when a comment was begun or sent while it was on its way
    assert script.index("await fetch('/'") < script.index("n===posts&&!busy()") < script.index(".replaceWith(")
    assert f"const RELOAD={board.RELOAD_S * 1000}" in script
    assert "history.replaceState(null,'',location.pathname)" in script
    b(run, "add", "one", "--seat", "user")
    assert "function busy()" not in page(run)  # a file run's page keeps its plain reload


def test_every_card_on_a_live_page_has_a_comment_box(prun):
    # past a column's first 20, the rest fold under "N more", each still with its box
    for i in range(22):
        assert b(prun, "add", f"later {i}", "--needs", "T1", "--seat", "user") == 0
    html = page(prun, server=True)
    assert html.count("<form") == 24 and all(f'id="t-T{n}"' in html for n in range(1, 25))
    assert html.count('<details class="more"><summary>and 2 more</summary>') == 1
    assert "more in board.md" not in html


def test_landing_on_a_folded_card_opens_its_fold_and_an_open_fold_holds_the_reload(prun):
    script = page(prun, server=True)
    script = script[script.index("<script>") :]
    opens = "const more=at.closest('details.more');if(more)more.open=true;"
    assert opens in script and script.index(opens) < script.index("at.scrollIntoView")
    assert "details.cm[open],details.more[open]" in script


def test_the_file_page_still_points_past_its_first_20_to_board_md(run):
    assert b(run, "add", "first", "--seat", "user") == 0
    for i in range(22):
        assert b(run, "add", f"later {i}", "--needs", "T1", "--seat", "user") == 0
    html = page(run)
    assert "and 2 more in board.md" in html and 'class="more"' not in html


def test_agent_team_human_names_the_person_who_answers_and_grades(run, monkeypatch, capsys):
    monkeypatch.setenv("AGENT_TEAM_HUMAN", "Sam")
    b(run, "add", "a", "--seat", "sam")
    b(run, "add", "b", "--seat", "sam")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "block", "T1", "which sort?", "--human", "--seat", "agent1") == 0
    assert "T1: waiting on Sam (which sort?)" in capsys.readouterr().out
    assert tickets(run)["T1"]["state"] == "waiting"
    assert "## Waiting on Sam" in (run / "board.md").read_text()
    b(run, "take", "T2", "--seat", "agent4")
    b(run, "put", "T2", "--done", "--seat", "agent4")
    assert b(run, "grade", "T2", "clean", "--seat", "user") != 0  # `user` is no one's seat now
    assert b(run, "grade", "T2", "clean", "--seat", "sam") == 0


def test_a_question_recorded_before_0_8_0_still_waits_on_the_person(run, monkeypatch):
    # Before 0.8.0 a block event marked a question with the person's seat as its key.
    monkeypatch.setenv("AGENT_TEAM_HUMAN", "Sam")
    ts = "2026-11-20T00:0%d:00+00:00"
    events = [
        {"op": "add", "id": "T1", "title": "one", "by": "sam", "ts": ts % 0},
        {"op": "take", "id": "T1", "by": "agent1", "model": "opus", "ts": ts % 1},
        {"op": "block", "id": "T1", "by": "agent1", "text": "which?", "sam": True, "ts": ts % 2},
    ]  # fmt: skip
    (run / "tickets.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    assert tickets(run)["T1"]["state"] == "waiting"


def test_the_page_sends_no_referrer_with_its_font_request(run):
    # the board's address (a tailnet name on a server) must not reach the font host
    assert b(run, "render") == 0
    page = (run / "board.html").read_text()
    links = re.findall(r"<link [^>]*https?://[^>]*>", page)
    assert links and all('referrerpolicy="no-referrer"' in link for link in links)
    assert '<meta name="referrer"' not in page  # a page-wide policy would null the comment Origin


def test_a_title_from_outside_is_read_from_stdin_and_never_reaches_the_shell(run, tmp_path):
    """A Linear title is someone else's text: passed as `-` in a quoted heredoc, `$(...)` in it
    stays text."""
    script = Path(board.__file__)
    line = (f"{sys.executable} {script} --run {run} add --id ENG-42 --seat user - <<'TITLE'\n"
            "Fix $(touch pwned) and `touch pwned2`\nTITLE\n")
    got = subprocess.run(["/bin/sh", "-c", line], cwd=tmp_path, capture_output=True, text=True,
                         env={**os.environ, "BOARD_LIVE": "0"})
    assert got.returncode == 0, got.stderr
    assert tickets(run)["ENG-42"]["title"] == "Fix $(touch pwned) and `touch pwned2`"
    assert not (tmp_path / "pwned").exists() and not (tmp_path / "pwned2").exists()


# ------------------------------------------------------------------------------ gates on others


def holds_now(run: Path) -> dict:
    return board.holds_now(run, board.read_events(run)[0])


def test_a_seat_refused_a_ticket_not_its_own_holds_nobody(run, monkeypatch, capsys):
    b(run, "add", "work", "--seat", "user")
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    b(run, "note", "T1", "here", "--worktree", str(run), "--seat", "agent1")
    monkeypatch.setattr(board.holds, "left_running", lambda wt, seat, r: ["41 node"] if seat == "agent1" else [])
    for command in (("drop", "T1", "x"), ("put", "T1"), ("put", "T1", "--done"), ("block", "T1", "x"), ("done", "T1")):
        capsys.readouterr()
        assert b(run, *command, "--seat", "agent4") == 1
        assert "41 node" not in capsys.readouterr().err and holds_now(run) == {}
    assert b(run, "note", "T1", "seen", "--pr", "7", "--seat", "agent4") == 0  # a note, nothing moves
    assert holds_now(run) == {} and tickets(run)["T1"]["state"] == "taken"
    assert b(run, "drop", "T1", "x", "--seat", "orchestrator") == 1  # a chief may: its seat is held
    assert list(holds_now(run)) == ["agent1"] and list(holds_now(run)["agent1"]) == ["running"]


def test_a_pr_whose_lane_is_closed_comes_before_new_work(run, monkeypatch, capsys):
    b(run, "add", "one", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "put", "T1", "--pr", "7", "--seat", "agent4")
    b(run, "add", "two", "--seat", "user")
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "failing checks")
    # agent4 is still in the roster, but its tab is closed
    live(run, monkeypatch, {"orchestrator": "block:0000-1", "agent1": "block:0000-2"})
    capsys.readouterr()
    assert b(run, "take", "T2", "--seat", "agent1") == 1
    assert "PR 7 (T1) has failing checks" in capsys.readouterr().err
    live(run, monkeypatch, {"orchestrator": "block:0000-1", "agent1": "block:0000-2", "agent4": "block:0000-3"})
    assert b(run, "take", "T2", "--seat", "agent1") == 0


def test_take_with_no_id_carries_on_with_the_pr_of_the_ticket_it_takes(run, monkeypatch):
    b(run, "add", "one", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "note", "T1", "up", "--pr", "7", "--seat", "agent1")
    b(run, "reopen", "T1", "not done", "--seat", "orchestrator")
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "2 open review threads")
    assert b(run, "take", "--seat", "agent4") == 0
    assert tickets(run)["T1"]["seat"] == "agent4"


def github_pr(monkeypatch, threads: list[bool], head: str = "abc") -> None:
    """A fake GitHub for `board ready`: PR 7 at `head`, reviewed, green, with these threads, PRRT_0 first."""
    p = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "mergeable": "MERGEABLE",
         "reviewThreads": {"nodes": [{"id": f"PRRT_{i}", "isResolved": r} for i, r in enumerate(threads)]},
         "reviews": {"nodes": []}, "comments": {"nodes": []}}  # fmt: skip
    green = {"statusCheckRollup": {"state": "SUCCESS"}}
    r = {"nameWithOwner": "O/R", "defaultBranchRef": {"name": "main", "target": green}}
    monkeypatch.setattr(board, "whole_pr", lambda n, cwd, repo: (r, p, green))
    monkeypatch.setattr(board, "unreviewed", lambda p, suites: ([], {}))


def test_a_failed_ready_takes_back_an_earlier_pass_at_the_same_head(run, monkeypatch):
    def ready() -> bool:
        return board.was_ready(board.read_events(run)[0], "7", "abc", "o/r")

    github_pr(monkeypatch, [True])
    assert b(run, "ready", "7") == 0 and ready()
    assert not board.was_ready(board.read_events(run)[0], "7", "abc", "other/x")  # PR 7 of another repo
    github_pr(monkeypatch, [True, False])  # a thread opened, the head did not move
    assert b(run, "ready", "7") == 1 and not ready()
    github_pr(monkeypatch, [True, True])
    assert b(run, "ready", "7") == 0 and ready()


def test_ready_names_each_open_thread_by_its_id(run, monkeypatch, capsys):
    github_pr(monkeypatch, [True, False, False])
    assert b(run, "ready", "7") == 1
    out, err = capsys.readouterr()
    assert "unresolved review threads: 2 (PRRT_1, PRRT_2)\n" in out and "PRRT_0" not in out
    assert "PR 7 is not ready: 2 review threads open" in err
    github_pr(monkeypatch, [True])
    assert b(run, "ready", "7") == 0
    assert "unresolved review threads: 0\n" in capsys.readouterr().out
    assert "reviewThreads(first: 100, after: $threads) { nodes { id isResolved }" in board.READY_QUERY


def test_ready_acts_as_the_seat_it_is_given(run, monkeypatch):
    b(run, "add", "one", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    github_pr(monkeypatch, [])
    assert b(run, "--seat", board.human.seat(), "ready", "7") == 0  # the person is not refused
    assert holds_now(run) == {}
    assert b(run, "ready", "7") == 1  # the orchestrator is: no run recorded
    assert "agent1" in holds_now(run)


CURRENT_NAME = board.current_name  # conftest puts a stand-in there for every test


@pytest.fixture
def renamed(run, tmp_path, monkeypatch):
    """T1 is on PR 7, in a worktree whose origin has the repo's old name. GitHub says the new one, and nothing
    while tmp/gh-fails is there; each question it is asked is a line in tmp/asked."""
    tree = tmp_path / "wt"
    tree.mkdir()
    git(tree, "init", "-q")
    git(tree, "remote", "add", "origin", "https://github.com/old/app.git")
    (tmp_path / "bin").mkdir()
    gh = tmp_path / "bin" / "gh"
    gh.write_text(f'''#!/bin/bash
echo "$*" >> {tmp_path}/asked
[[ ! -e {tmp_path}/gh-fails && $1 == repo && $2 == view ]] || exit 1
if [[ $3 == old/app ]]; then echo New/App; else echo "$3"; fi
''')
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    monkeypatch.delenv("GH_REPO")
    monkeypatch.setattr(board, "current_name", CURRENT_NAME)
    CURRENT_NAME.cache_clear()
    b(run, "add", "one", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "note", "T1", "up", "--worktree", str(tree), "--pr", "7", "--seat", "agent1")
    github_pr(monkeypatch, [])
    yield tmp_path
    CURRENT_NAME.cache_clear()


@pytest.mark.parametrize("argv", [
    ["--run", "R", "--seat", "orchestrator", "ready", "7", "--repo", "new/app"],
    ["ready", "--repo", "new/app", "7", "--seat", "orchestrator", "--run", "R"],
    ["ready", "--run", "R", "--seat", "orchestrator", "--repo", "new/app", "7"],
    ["--seat", "orchestrator", "ready", "7", "--run", "R", "--repo", "New/App"],
])  # fmt: skip
def test_ready_finds_a_ticket_by_its_repos_new_name_in_every_option_order(run, renamed, capsys, argv):
    assert board.main([str(run) if a == "R" else a for a in argv]) == 1
    assert "T1 has no real run recorded" in capsys.readouterr().err


def test_a_stopped_ticket_holds_its_pr_under_the_repos_new_name(run, renamed, capsys):
    ready = board.event("orchestrator", "ready", board.NO_TICKET, pr=7, head="abc", repo="new/app", text="passed")
    recorded(run, ready)
    assert board.was_ready(board.read_events(run)[0], "7", "abc", "new/app")
    b(run, "finding", "T1", "lost row", "--new", "first", "--seat", "agent1")
    b(run, "finding", "T1", "1", "--seat", "agent1")
    assert not board.was_ready(board.read_events(run)[0], "7", "abc", "new/app")
    capsys.readouterr()
    assert b(run, "ready", "7", "--repo", "new/app") == 1
    assert "T1 has 2 findings of" in capsys.readouterr().err


def test_ready_says_when_no_ticket_has_the_pr_and_names_one_with_that_number_elsewhere(run, renamed, capsys):
    assert b(run, "ready", "7", "--repo", "other/x") == 0  # really another repo: not T1's PR
    assert "  ticket: none on this board has PR 7 in other/x; T1 has that number in old/app\n" in capsys.readouterr().out
    assert b(run, "ready", "8", "--repo", "other/x") == 0
    assert "  ticket: none on this board has PR 8 in other/x\n" in capsys.readouterr().out
    CURRENT_NAME.cache_clear()
    (renamed / "gh-fails").touch()
    assert b(run, "ready", "7", "--repo", "new/app") == 0
    assert "none on this board has PR 7 in new/app; T1 has that number in old/app\n" in capsys.readouterr().out


def test_github_is_asked_for_a_repos_name_once_and_only_for_a_ticket_with_that_number(run, renamed):
    b(run, "ready", "8", "--repo", "new/app")
    b(run, "ready", "7", "--repo", "old/app")  # the name the worktree has
    assert not (renamed / "asked").exists()
    for _ in range(2):
        b(run, "ready", "7", "--repo", "new/app")
    assert (renamed / "asked").read_text().splitlines() == ["repo view old/app --json nameWithOwner --jq .nameWithOwner"]


def test_a_regression_audit_takes_back_an_earlier_pass_while_it_is_open(run, monkeypatch):
    def ready() -> bool:
        return board.was_ready(board.read_events(run)[0], "7", "abc", "o/r")

    monkeypatch.setattr(board, "pr_facts", lambda pr, cwd, repo: {"merged": True, "rounds": 1, "lines": 40})
    b(run, "add", "base", "--seat", "user")
    b(run, "add", "on top", "--needs", "T1", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "6", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "done", "T1", "--seat", "orchestrator")
    b(run, "take", "T2", "--seat", "agent1")
    b(run, "put", "T2", "--pr", "7", "--seat", "agent1")
    b(run, "norun", "T2", "a comment", "--seat", "orchestrator")
    github_pr(monkeypatch, [True])
    assert b(run, "ready", "7") == 0 and ready()
    assert b(run, "regression", "T1", "sign-in fails since the merge", "--seat", "agent4") == 0
    assert tickets(run)["T2"]["held_by"] == "T3" and not ready()  # the head did not move
    b(run, "take", "T3", "--seat", "agent4")
    b(run, "put", "T3", "--done", "--seat", "agent4")
    assert ready()  # the audit is done: the pass at that head stands again


def test_a_clear_row_names_its_repo_when_the_column_holds_more_than_one():
    def row(repo):
        return {"ts": "2026-12-09T10:00:00+00:00", "state": "clean", "text": "PR 7: nothing left", "head": "abc", "key": repo, "repo": repo}

    one, two = row("o/old"), row("o/new")
    assert "· clean · PR 7: nothing left ·" in board.clear_line(one, {"clear": [one], "pinged": set(), "on_ticket": set()})
    both = {"clear": [two, one], "pinged": set(), "on_ticket": set()}  # the run moved repos: two PR 7s
    assert [board.clear_line(e, both).split(" · ")[2] for e in both["clear"]] == ["o/new PR 7: nothing left", "o/old PR 7: nothing left"]


def test_a_clear_row_of_a_pr_on_no_ticket_says_it_is_on_the_page_only(run, tmp_path):
    a, b_ = tmp_path / "a", tmp_path / "b"  # worktrees of two repos, each with a PR 7
    for wt, repo in ((a, "o/a"), (b_, "o/b")):
        subprocess.run(["git", "init", "-q", str(wt)], check=True)
        subprocess.run(["git", "-C", str(wt), "remote", "add", "origin", f"https://github.com/{repo}.git"], check=True)
    b(run, "add", "in a", "--worktree", str(a), "--seat", "orchestrator")
    b(run, "note", "T1", "up", "--pr", "7", "--seat", "orchestrator")
    b(run, "add", "in b", "--worktree", str(b_), "--seat", "orchestrator")
    b(run, "note", "T2", "up", "--pr", "8", "--seat", "orchestrator")
    row = {"ts": "2026-12-09T10:00:00+00:00", "op": "clear", "id": board.NO_TICKET, "state": "clean",
           "text": "PR 7: nothing left", "head": "abc", "pr": 7}  # fmt: skip
    rows = [{**row, "key": "k1", "repo": "o/a"}, {**row, "key": "k2", "repo": "o/b"}, {**row, "key": "k3", "repo": "o/b", "pr": 8}]
    events = board.read_events(run)[0] + rows
    v = board.board_view(run, events, None)
    told = {e["key"]: board.clear_line(e, v).rsplit(" · ", 1)[1] for e in v["clear"]}
    # PR 7 of o/b is on no ticket: the ticket on a PR 7 is in o/a
    assert told == {"k1": "not told yet", "k2": "on no ticket: not told", "k3": "not told yet"}


def test_an_open_pr_needs_its_tickets_handoff_and_a_merged_one_its_outcome(run, monkeypatch, capsys):
    states = {"12": "OPEN", "13": "MERGED"}
    monkeypatch.setattr(board, "pr_state", lambda run, t: states[str(t["pr"])])
    b(run, "add", "an open PR nobody took", "--pr", "12", "--seat", "user")
    b(run, "add", "merged in review", "--seat", "user")
    b(run, "take", "T2", "--seat", "agent1")
    b(run, "put", "T2", "--pr", "13", "--seat", "agent1")
    b(run, "handoff", "T2", "merged; record it; nothing", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "left") == 1
    out = capsys.readouterr().out
    assert "T1 has no handoff" in out and "PR 13 (T2) merged with no outcome recorded" in out
    b(run, "handoff", "T1", "open; waits on a build; run it", "--seat", "orchestrator")
    states["13"] = "OPEN"  # as if the merge had not happened: then T2's handoff is enough
    capsys.readouterr()
    assert b(run, "left") == 0


def test_left_names_what_stops_the_team_ending_until_each_is_done(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], [("src/x.py", 3, 1)])})
    monkeypatch.setattr(board, "pr_state", lambda run, t: "CLOSED")  # PR 11, once T2 is done
    b(run, "add", "merged", "--seat", "user")
    b(run, "add", "pr open", "--seat", "user")
    b(run, "add", "in hand", "--seat", "user")
    b(run, "add", "never started", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "take", "T2", "--seat", "agent4")
    b(run, "put", "T2", "--pr", "11", "--seat", "agent4")
    b(run, "block", "T2", "waits on a ruling", "--seat", "agent4")
    b(run, "take", "T3", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "left") == 1
    out = capsys.readouterr().out
    assert "T3 is taken by agent1" in out and "PR 11" not in out  # an open PR needs only its handoff
    assert "T2 has no handoff" in out and "T3 has no handoff" in out
    assert "T1" not in out and "T4" not in out  # merged and recorded; never started
    b(run, "drop", "T3", "out of time", "--seat", "agent1")
    b(run, "handoff", "T2", "blocked; ruling; rerun review", "--seat", "agent4")
    b(run, "handoff", "T3", "red test; the fix; next seat", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "left") == 0  # PR 11 still open, carried on by T2's handoff
    b(run, "done", "T2", "PR closed", "--seat", "user")  # the person may close it unrun
    capsys.readouterr()
    assert b(run, "left") == 0
    assert "nothing left" in capsys.readouterr().out


def test_left_needs_a_handoff_for_work_reopened_after_its_merge(run, monkeypatch, capsys):
    github(monkeypatch, {10: (True, ["a"], [("src/x.py", 3, 1)])})
    b(run, "add", "merged once", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "10", "--seat", "agent1")
    b(run, "outcome", "T1", "--seat", "orchestrator")
    b(run, "done", "T1", "--seat", "user")
    b(run, "reopen", "T1", "it broke the page", "--seat", "orchestrator")
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "block", "T1", "waits on a ruling", "--seat", "agent4")
    capsys.readouterr()
    assert b(run, "left") == 1
    assert "T1 has no handoff" in capsys.readouterr().out


def test_left_refuses_when_a_board_record_cannot_be_read(run, capsys):
    b(run, "add", "anything", "--seat", "user")
    with (run / "tickets.jsonl").open("a") as f:
        f.write("{not json\n")
    capsys.readouterr()
    assert b(run, "left") != 0
    assert "1 board record could not be read" in capsys.readouterr().err


def test_left_needs_a_new_handoff_once_handed_off_work_is_taken_again(run, monkeypatch, capsys):
    monkeypatch.setattr(board, "now", lambda: "2026-01-01T10:00:00+00:00")  # all in one second
    b(run, "add", "slow page", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "handoff", "T1", "blocked on a ruling; the ruling; rerun", "--seat", "agent1")
    b(run, "block", "T1", "waits on a ruling", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "left") == 0
    b(run, "reopen", "T1", "ruled", "--seat", "orchestrator")
    b(run, "take", "T1", "--seat", "agent4")
    b(run, "block", "T1", "a different blocker", "--seat", "agent4")
    capsys.readouterr()
    assert b(run, "left") == 1
    assert "T1 has no handoff" in capsys.readouterr().out


@pytest.mark.parametrize(
    "state, says", [("OPEN", "is still open"), ("MERGED", "merged with no outcome recorded"), (None, "could not be read")]
)
def test_left_holds_a_done_ticket_whose_pr_is_not_closed(run, monkeypatch, capsys, state, says):
    monkeypatch.setattr(board, "pr_state", lambda run, t: state)
    b(run, "add", "gave up", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "12", "--seat", "agent1")
    b(run, "done", "T1", "abandoned", "--seat", "user")
    capsys.readouterr()
    assert b(run, "left") == 1
    assert f"PR 12 (T1) {says}" in capsys.readouterr().out


def test_left_end_closes_the_board_to_changes_only_when_nothing_is_left(run, capsys):
    b(run, "add", "in hand", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "left", "--end", "--seat", "user") == 1
    assert not board.ended_marker(run).exists()
    b(run, "drop", "T1", "out of time", "--seat", "agent1")
    b(run, "handoff", "T1", "red test; the fix; next seat", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "left", "--end", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent4") == 1
    assert "the team has ended" in capsys.readouterr().err


def test_a_pr_with_no_known_repo_is_unreadable_not_read_from_the_callers_checkout(run, monkeypatch):
    monkeypatch.delenv("GH_REPO")
    monkeypatch.setattr(board, "gh_graphql", lambda *a: pytest.fail("asked GitHub with no repo"))
    assert board.pr_state(run, {"pr": 12, "worktree": None}) is None


def test_left_refuses_a_run_folder_that_is_missing(tmp_path, capsys):
    assert b(tmp_path / "gone", "left", "--end", "--seat", "user") != 0
    assert "holds no run" in capsys.readouterr().err
    assert not (tmp_path / "gone").exists()


def test_left_counts_only_tickets_this_run_picked_up():
    old = {"op": "take", "id": "T1", "run_id": "r1"}
    new = [{"op": "add", "id": "T2", "run_id": "r2"}, {"op": "reopen", "id": "T3", "run_id": "r2"}]
    mine, _ = board.run_attempts([{"op": "add", "id": "T1", "run_id": "r1"}, old, *new], "r2")
    assert mine == {"T2", "T3"}


@pytest.fixture
def said(prun, monkeypatch):
    """Runs a board command on `prun`, or saves `seat`'s comment on T1, at a second (and its fraction) of 05:40 UTC."""

    def at(when: float, *argv: str, seat: str = "") -> None:
        ts = f"2026-12-31T05:40:{int(when):02}"
        monkeypatch.setattr(board, "now", lambda: f"{ts}+00:00")
        if seat:
            board.add_comment(prun, seat, "T1", *argv)
            # the record's own dict: the stand-in stamps a comment with the real time, as Postgres does
            board.store.store_for(prun).comments("T1")[-1]["ts"] = f"{ts}.{round(when % 1 * 1e6):06}+00:00"
        else:
            assert b(prun, *argv) == 0

    (prun / "store.json").write_text("{}")  # a real run's folder has one: `left` refuses a folder that holds no run
    at(10, "block", "T1", "did the click work?", "--human", "--seat", "orchestrator")
    return at


LEFT = [("--seat", "orchestrator", "left"), ("left", "--seat", "orchestrator")]


@pytest.mark.parametrize("left", LEFT)
@pytest.mark.parametrize("answer", [
    ("comment", "T1", "thanks, that is it"),
    ("note", "T1", "user: it worked"),
    ("block", "T1", "and the second click?", "--human"),
    ("done", "T1", "I see now"),
], ids=lambda a: a[0])  # fmt: skip
def test_left_names_a_reply_from_the_person_until_the_orchestrator_answers(prun, said, capsys, left, answer):
    said(20.5, "I see now", seat="user")
    said(30, "handoff", "T1", "waits on the user; the click; ask again", "--seat", "orchestrator")  # Slack never shows it
    capsys.readouterr()
    assert b(prun, *left) == 1
    out = capsys.readouterr().out
    assert re.search(r"^- T1 \(\d\d-\d\d \d\d:40\): the user replied and nobody answered: ", out)
    assert "`board comment T1 '<answer>'`" in out and '`board done T1 "<their words>"`' in out
    assert "I see now" not in out and len(out.splitlines()) == 1
    if answer[0] == "comment":
        said(40, answer[2], seat="orchestrator")
    else:
        said(40, *answer, "--seat", "orchestrator")
    assert b(prun, *left) == 0


@pytest.mark.parametrize("left", LEFT)
@pytest.mark.parametrize("when, seat", [(5, "user"), (20, "agent1"), (10.9, "user")],
                         ids=["before the question", "another seat's", "in the question's second"])  # fmt: skip
def test_left_names_no_comment_that_is_not_an_unanswered_reply(prun, said, left, when, seat):
    said(when, "a word", seat=seat)
    said(30, "handoff", "T1", "waits on the user; the click; ask again", "--seat", "orchestrator")
    assert b(prun, *left) == 0


def test_left_names_an_unanswered_reply_to_a_question_an_earlier_run_asked(prun, said, capsys):
    board.store.store_for(prun).run_id = "the next run"
    said(20, "I see now", seat="user")
    capsys.readouterr()
    assert b(prun, "left", "--seat", "orchestrator") == 1
    out = capsys.readouterr().out
    assert out.startswith("- T1 (") and len(out.splitlines()) == 1  # T2, that run's too, is no work of this one
    said(40, "thanks", seat="orchestrator")
    assert b(prun, "left", "--seat", "orchestrator") == 0


@pytest.mark.parametrize("end", [(*left, "--end") for left in LEFT] + [("left", "--end", "--seat", "orchestrator")])
def test_left_end_keeps_the_board_open_while_a_reply_is_owed(prun, said, end):
    said(20, "I see now", seat="user")
    said(30, "handoff", "T1", "waits on the user; the click; ask again", "--seat", "orchestrator")
    assert b(prun, *end) == 1 and not board.ended_marker(prun).exists()
    said(40, "thanks", seat="orchestrator")
    assert b(prun, *end) == 0 and board.ended_marker(prun).exists()


def test_a_comment_is_refused_once_the_team_has_ended(run, monkeypatch):
    saved = []
    monkeypatch.setattr(board, "pg_store", lambda run: type("S", (), {"append_comment": lambda *a: saved.append(a)})())
    b(run, "add", "anything", "--seat", "user")
    b(run, "left", "--end", "--seat", "user")
    with pytest.raises(board.BoardError, match="the team has ended"):
        board.add_comment(run, "user", "T1", "one more thing")
    assert not saved
    assert b(run, "left", "--resume", "--seat", "user") == 0
    board.add_comment(run, "user", "T1", "one more thing")
    assert len(saved) == 1


def test_a_comment_goes_to_the_seat_that_took_the_ticket_while_it_waited_for_the_lock(prun, monkeypatch):
    real = board.locked

    @contextlib.contextmanager
    def after_a_take(run):
        monkeypatch.setattr(board, "locked", real)
        assert b(run, "take", "T1", "--seat", "agent1") == 0
        with real(run):
            yield

    monkeypatch.setattr(board, "locked", after_a_take)
    assert board.add_comment(prun, "user", "T1", "hi")["seat"] == "agent1"


def test_a_comment_reads_its_ticket_alone(prun, monkeypatch):
    record = type(board.store.store_for(prun))
    real, asked = record.event_lines, []

    def read(self, ticket=None):
        asked.append(real(self, ticket))
        return asked[-1]

    monkeypatch.setattr(record, "event_lines", read)
    assert board.add_comment(prun, "user", "T1", "hi")["id"] == "T1"
    assert [{json.loads(ln)["id"] for ln in lines} for lines in asked] == [{"T1"}]


def test_left_end_closes_only_its_own_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BOARD_LIVE", "0")
    runs = []
    for name in ("first", "second"):
        r = tmp_path / name
        r.mkdir()
        (r / "agents.json").write_text(json.dumps(ROSTER))
        runs.append(r)
    lock = tmp_path / "team" / "board.lock"  # a Postgres team's runs share one lock
    lock.parent.mkdir()
    real = board.store.store_for

    class SharedLock:
        def __init__(self, run):
            self.real = real(run)

        def __getattr__(self, name):
            return getattr(self.real, name)

        def lock_path(self):
            return lock

    monkeypatch.setattr(board.store, "store_for", SharedLock)
    assert b(runs[0], "left", "--end", "--seat", "user") == 0
    assert (runs[0] / "ended").exists()
    assert b(runs[1], "add", "next run's work", "--seat", "user") == 0
    assert not (tmp_path / "team" / "ended").exists()


def test_only_the_orchestrator_or_the_person_ends_the_board_and_only_once(run, capsys):
    b(run, "add", "anything", "--seat", "user")
    assert b(run, "left", "--end", "--seat", "agent1") != 0
    assert not board.ended_marker(run).exists()
    assert b(run, "left", "--end", "--seat", "orchestrator") == 0
    capsys.readouterr()
    assert b(run, "left", "--end", "--seat", "orchestrator") != 0
    assert "already closed" in capsys.readouterr().err
    assert b(run, "left", "--resume", "--seat", "agent1") != 0
    assert board.ended_marker(run).exists()


def test_a_pr_whose_named_worktree_is_gone_is_unreadable(run, monkeypatch, tmp_path):
    monkeypatch.setattr(board, "gh_graphql", lambda *a: pytest.fail("asked GitHub about another repo's PR"))
    assert board.pr_state(run, {"pr": 12, "worktree": str(tmp_path / "removed")}) is None


def test_a_handoff_counts_only_after_the_last_reopen_and_only_from_this_run():
    events = [
        {"op": "add", "id": "T1", "run_id": "r1"},
        {"op": "take", "id": "T1", "run_id": "r1"},
        {"op": "handoff", "id": "T1", "run_id": "r1"},
        {"op": "reopen", "id": "T1", "run_id": "r2"},
    ]
    mine, handed = board.run_attempts(events, "r2")
    assert mine == {"T1"} and handed == set()
    late = {"op": "handoff", "id": "T1", "run_id": "r1"}  # an earlier run's, written after
    assert board.run_attempts([*events, late], "r2")[1] == set()
    assert board.run_attempts([*events, {**late, "run_id": "r2"}], "r2")[1] == {"T1"}


def test_left_will_not_end_and_reopen_in_one_call(run):
    with pytest.raises(SystemExit):
        b(run, "left", "--end", "--resume", "--seat", "user")
    assert not board.ended_marker(run).exists()


# ------------------------------------------------------------------- argument shapes seats guess


def test_run_may_come_after_the_subcommand(run):
    b(run, "add", "one", "--seat", "user")
    assert board.main(["take", "T1", "--run", str(run), "--seat", "agent1"]) == 0
    assert tickets(run)["T1"]["seat"] == "agent1"


def test_show_with_an_id_prints_one_ticket_and_without_one_the_board(run, capsys):
    b(run, "add", "one", "--seat", "user")
    b(run, "add", "two", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "note", "T1", "found the cause", "--seat", "agent1")
    b(run, "handoff", "T1", "half done; tests left", "--seat", "agent1")
    capsys.readouterr()
    assert b(run, "show", "T1") == 0
    out = capsys.readouterr().out
    assert "**T1** one" in out and "found the cause" in out and "half done; tests left" in out
    assert "**T2**" not in out
    assert b(run, "show", "T1", "--json") == 0
    assert json.loads(capsys.readouterr().out)["id"] == "T1"
    with (run / "tickets.jsonl").open("a") as f:
        f.write("{not json\n")
    assert b(run, "show", "T1") == 0
    assert "1 unreadable lines in tickets.jsonl" in capsys.readouterr().err
    assert b(run, "show") == 0
    assert "**T2** two" in capsys.readouterr().out


def test_size_leaves_terraform_lockfiles_out():
    assert not board.sized(".terraform.lock.hcl") and not board.sized("infra/.terraform.lock.hcl")
    assert board.sized("infra/main.tf")


def test_ready_refuses_a_real_run_at_an_older_head(run, monkeypatch, capsys):
    b(run, "add", "one", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    board.change(run, lambda _: [board.event("agent1", "ran", "T1", text="ran `true`: exit 0", code=0, head="def4567890ab")])
    github_pr(monkeypatch, [], head="abc1234567cd")
    capsys.readouterr()
    assert b(run, "ready", "7") == 1
    assert "real run on def4567890, PR head abc1234567: run it again on the PR head" in capsys.readouterr().err
    board.change(run, lambda _: [board.event("agent1", "ran", "T1", text="ran `true`: exit 0", code=0, head="abc1234567cd", dirty=True)])
    assert b(run, "ready", "7") == 1
    assert "real run on uncommitted changes" in capsys.readouterr().err
    board.change(run, lambda _: [board.event("agent1", "ran", "T1", text="ran `true`: exit 0", code=0, head="abc1234567cd")])
    assert b(run, "ready", "7") == 0


def test_a_real_run_records_the_commit_it_started_on(run, tmp_path):
    """A commit made while the command runs was not run: `board ready` must see the run as stale."""
    wt = tmp_path / "wt"
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    git = ["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    before = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "--seat", "agent1", "ran", "T1", "git -c user.name=t -c user.email=t@t commit -q --allow-empty -m two") == 0
    assert tickets(run)["T1"]["ran"]["head"] == before and not tickets(run)["T1"]["ran"].get("dirty")
    (wt / "edit.py").write_text("x = 1\n")
    assert b(run, "--seat", "agent1", "ran", "T1", "true") == 0
    assert tickets(run)["T1"]["ran"]["dirty"]  # it ran an edit no commit holds


@pytest.mark.parametrize("order", [p for p in permutations("rsvb") if p.index("v") < p.index("b")])
def test_ran_in_the_background_returns_at_once_then_records_the_run_and_tells_the_seat(run, tmp_path, monkeypatch, capsys, order):
    args = {"r": ["--run", str(run)], "s": ["--seat", "agent1"], "v": ["ran"], "b": ["--bg"]}
    options = [a for k in order for a in args[k]]
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".cache/T1").mkdir(parents=True)
    b(run, "add", "one", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    sent = tmp_path / "sent.json"
    stub = tmp_path / "team_stub.py"
    stub.write_text(f"import json, sys\nopen({str(sent)!r}, 'w').write(json.dumps(sys.argv[1:]))\n")
    started, real = [], subprocess.Popen

    def detached(argv, **kw):
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        line = argv[2].replace(str(SCRIPTS / "team.py"), str(stub))
        started.append(real(["bash", "-c", line], **kw))
        return started[-1]

    monkeypatch.setattr(board.subprocess, "Popen", detached)
    capsys.readouterr()
    assert board.main([*options, "T1", "exit 3"]) == 0
    assert len(started) == 1 and started[0].wait(timeout=5) == 0
    log = re.search(r"log (\S+\.log)", capsys.readouterr().out).group(1)
    assert Path(log).parent == run / "ran"
    assert tickets(run)["T1"]["last"]["text"] == "ran `exit 3`: exit 3"
    args = json.loads(sent.read_text())
    assert args[args.index("send") + 1] == "agent1" and "--when-idle" in args
    assert args[-1] == f"T1: the real run did not pass, or was not recorded: the log says which — log {log}"
    assert Path(log).read_text().splitlines()[-1] == "T1: ran `exit 3`: exit 3"
    assert "scope: scratch (no commit)" in Path(log).read_text()
    key = "sk-ant-" + "a1" * 20
    assert board.main([*options, "T1", "--", f"true {key}"]) == 0
    assert len(started) == 2 and started[1].wait(timeout=5) == 0
    log = re.search(r"log (\S+\.log)", capsys.readouterr().out).group(1)
    output = Path(log).read_text()
    assert "scope: scratch (no commit)" in output and "ran `true [secret hidden]`: exit 0" in output
    assert key not in output + sent.read_text()
    assert json.loads(sent.read_text())[-1] == f"T1: the real run passed, see scope in log {log}"


BG_R, BG_S, BG_C = "<run>", "agent1", "pwd; echo $TEAM_SEAT; exit 3"
# Every order board takes its own --run/--seat in, with a `bg` or `ran --bg` command: after the command, they once
# reached `git push` (2026-12-19).
BG_ORDERS = [
    ["--run", BG_R, "--seat", BG_S, "bg", "T1", "--", BG_C],
    ["bg", "--run", BG_R, "--seat", BG_S, "T1", "--", BG_C],
    ["bg", "T1", "--run", BG_R, "--seat", BG_S, "--", BG_C],
    ["bg", "T1", "--", BG_C, "--run", BG_R, "--seat", BG_S],
    ["bg", "T1", "--seat", BG_S, "--", BG_C, "--run", BG_R],
    ["bg", "T1", f"--run={BG_R}", f"--seat={BG_S}", "--", BG_C],
    ["bg", "T1", "--", BG_C, f"--run={BG_R}", f"--seat={BG_S}"],
    ["ran", "--bg", "T1", "--", BG_C, "--run", BG_R, "--seat", BG_S],
    ["ran", "T1", "--bg", "--", BG_C, "--run", BG_R, "--seat", BG_S],
    ["ran", "T1", "--bg", "--run", BG_R, "--seat", BG_S, "--", BG_C],
]


@pytest.mark.parametrize("order", BG_ORDERS, ids=[" ".join(o) for o in BG_ORDERS])
def test_bg_runs_any_command_detached_records_no_run_and_tells_the_seat_once(run, tmp_path, monkeypatch, capsys, order):
    wt = tmp_path / "wt"
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    git = ["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    subprocess.run([*git, "config", "status.showUntrackedFiles", "no"], check=True)  # an untracked file is still an edit
    sha = subprocess.run([*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    sent = tmp_path / "sent.jsonl"
    stub = tmp_path / "team_stub.py"
    stub.write_text(f"import json, sys\nopen({str(sent)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    real = subprocess.Popen

    def foreground(argv, **kw):  # runs the detached line now, with the send stubbed
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        p = real(["bash", "-c", argv[2].replace(str(SCRIPTS / "team.py"), str(stub))], env=kw["env"])
        p.wait()
        return p

    monkeypatch.setattr(board.subprocess, "Popen", foreground)
    capsys.readouterr()
    assert board.main([str(run) if w == BG_R else w.replace(BG_R, str(run)) for w in order]) == 0
    log = re.search(r"log (\S+\.log)", capsys.readouterr().out).group(1)
    said = [json.loads(ln) for ln in sent.read_text().splitlines()]
    if order[0] == "ran":  # the real run, recorded, of exactly the command
        assert Path(log).read_text().splitlines()[:2] == [str(wt), BG_S]
        assert f"T1: ran `{BG_C}`: exit 3" in Path(log).read_text()
        assert len(said) == 1 and said[0][-1].startswith("T1: the real run did not pass")
        return
    assert Path(log).name.startswith("T1+bg-") and Path(log).read_text().splitlines() == [str(wt), BG_S]
    assert not tickets(run)["T1"]["ran"] and not [e for e in board.read_events(run)[0] if e["op"] == "ran"]
    assert len(said) == 1 and said[0][-1] == f"T1: `{BG_C}` ended, exit 3, on {sha} — log {log}"
    (wt / "edit.py").write_text("x = 1\n")  # the check ran on an edit no commit holds
    assert b(run, "--seat", "agent1", "bg", "T1", "--", "true") == 0
    assert f"ended, exit 0, on {sha} with uncommitted edits — log " in json.loads(sent.read_text().splitlines()[-1])[-1]
    key = "sk-ant-api03-" + "A" * 40  # as the shell expanded it into the command
    assert b(run, "--seat", "agent1", "bg", "T1", "--", f"curl -H 'x-api-key: {key}' localhost; true") == 0
    assert "A" * 40 not in sent.read_text().splitlines()[-1]
    assert b(run, "--seat", "agent1", "bg", "T1", "--", "echo", "--run", "other") == 0  # the command's own, not this run
    assert "`echo --run other` ended, exit 0" in json.loads(sent.read_text().splitlines()[-1])[-1]


def test_bg_shortens_a_long_command_in_its_message_and_never_cuts_a_key_in_half(run, tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    wt.mkdir()
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    sent, stub = tmp_path / "sent.jsonl", tmp_path / "team_stub.py"
    stub.write_text(f"import json, sys\nopen({str(sent)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    real = subprocess.Popen

    def foreground(argv, **kw):  # runs the detached line now, with the send stubbed
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        p = real(["bash", "-c", argv[2].replace(str(SCRIPTS / "team.py"), str(stub))], env=kw["env"])
        p.wait()
        return p

    monkeypatch.setattr(board.subprocess, "Popen", foreground)

    def said(command):
        assert b(run, "--seat", "agent1", "bg", "T1", "--", command) == 0
        return json.loads(sent.read_text().splitlines()[-1])[-1]

    long = "echo " + "x" * 990 + "; pwd"
    assert len(long) == 1000
    got = said(long)
    log = max((run / "ran").glob("T1+bg-*.log"))
    assert len(got) < board.team.MAX_LINE
    assert got == f"T1: `{long[:200]}…` ended, exit 0, on unknown — log {log}"
    assert log.read_text().splitlines() == ["x" * 990, str(wt)]  # all of it ran
    whole = "echo " + "x" * 195
    assert f"`{whole}` ended" in said(whole)  # 200: not cut
    assert f"`{whole}…` ended" in said(whole + "y")
    key = "sk-ant-api03-" + "A" * 40
    for before in (150, 170, 190, 197):  # the characters before it: the cut falls inside it, or inside its mask
        got = said("echo " + "x" * (before - 6) + " " + key)
        assert "sk-" not in got and "AAA" not in got


@pytest.fixture
def typed_tree(run, tmp_path, monkeypatch):
    """T1's worktree; a detached line runs at once, with its message dropped."""
    wt = tmp_path / "wt"
    git(tmp_path, "init", "-q", str(wt))
    git(wt, "commit", "-q", "--allow-empty", "-m", "one")
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    (tmp_path / "team_stub.py").write_text("")
    real = subprocess.Popen

    def foreground(argv, **kw):
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        p = real(["bash", "-c", argv[2].replace(str(SCRIPTS / "team.py"), str(tmp_path / "team_stub.py"))], env=kw["env"])
        p.wait()
        return p

    def detach() -> None:
        monkeypatch.setattr(board.subprocess, "Popen", foreground)

    return wt, detach


TYPED = [*BG_ORDERS, *([w for w in o if w != "--bg"] for o in BG_ORDERS if "ran" in o),
         ["--seat", BG_S, "--run", BG_R, "ran", "T1", BG_C], ["ran", "--seat", BG_S, "--run", BG_R, "T1", "--", BG_C]]


@pytest.mark.parametrize("order", TYPED, ids=[" ".join(o) for o in TYPED])
def test_ran_and_bg_typed_in_a_subfolder_say_they_run_in_the_root(run, typed_tree, monkeypatch, capsys, order):
    wt, detach = typed_tree
    (wt / "my app").mkdir()
    monkeypatch.chdir(wt / "my app")
    if "bg" in order or "--bg" in order:
        detach()
    capsys.readouterr()
    argv = ["pwd > where" if w == BG_C else w.replace(BG_R, str(run)) for w in order]
    assert board.main(argv) == 0
    said = capsys.readouterr().err.splitlines()
    assert said[0] == f"T1: runs in {wt}, not in the folder you typed it in: put `cd 'my app' &&` in the command"
    assert len([ln for ln in said if "runs in" in ln]) == 1
    assert (wt / "where").read_text().strip() == str(wt)


@pytest.mark.parametrize("verb", ["ran", "bg"])
@pytest.mark.parametrize("typed", ["root", "outside", "gone", "secret"])
def test_ran_and_bg_say_nothing_more_when_typed_elsewhere_and_hide_a_secret(run, typed_tree, tmp_path, monkeypatch, capsys, verb, typed):
    wt, detach = typed_tree
    folder = {"root": wt, "outside": tmp_path, "gone": wt / "gone", "secret": wt / ("sk-ant-api03-" + "A" * 40)}[typed]
    folder.mkdir(exist_ok=True)
    monkeypatch.chdir(folder)
    if typed == "gone":
        folder.rmdir()
    if verb == "bg":
        detach()
    capsys.readouterr()
    assert b(run, "--seat", "agent1", verb, "T1", "--", "true") == 0
    err = capsys.readouterr().err
    assert ("runs in" in err) is (typed == "secret") and "A" * 40 not in err


def test_scratch_rm_removes_the_tickets_cache_in_its_exact_case_only(run, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    b(run, "add", "one", "--id", "ENG-7", "--seat", "user")
    scratch = tmp_path / ".cache" / "ENG-7"
    (scratch / "dist").mkdir(parents=True)
    (scratch / "dist" / "key.txt").write_text("k")
    assert b(run, "--seat", "agent1", "scratch-rm", "eng-7") == 1  # not the board's id
    assert b(run, "--seat", "agent1", "scratch-rm", "ENG-8") == 1  # not on the board
    assert (scratch / "dist" / "key.txt").exists()
    assert b(run, "--seat", "agent1", "scratch-rm", "ENG-7") == 0
    assert not scratch.exists() and f"removed {scratch}" in capsys.readouterr().out


def test_a_long_note_keeps_its_full_text_in_a_file_and_a_short_head_on_the_row(run):
    b(run, "add", "one", "--seat", "user")
    text = "x" * 300 + "y" * 300
    assert b(run, "--seat", "agent1", "note", "T1", text) == 0
    row = [e for e in board.read_events(run)[0] if e["op"] == "note"][-1]["text"]
    head, path = row.split(" … full text: ")
    assert head == "x" * 240 and Path(path).parent == run / "notes" and Path(path).read_text() == text + "\n"
    assert b(run, "--seat", "user", "drop", "T1", "z" * 301) == 2  # a why keeps its limit
    assert b(run, "--seat", "agent1", "note", "../../away", text) != 0
    assert not list(run.parent.glob("away-*")) and len(list((run / "notes").iterdir())) == 1
    assert b(run, "--seat", "agent1", "note", "T1", f"{text} sk-ant-api03-{'A' * 40}") == 0  # hidden as the row is
    assert not any("A" * 40 in p.read_text() for p in (run / "notes").iterdir())


@pytest.mark.parametrize("where", ["before the verb", "after the verb", "after the arguments"])
@pytest.mark.parametrize("verb, kind", [("round", "fix"), ("ruling", "redesign")])
def test_a_long_round_or_ruling_keeps_its_full_text_in_a_file(run, monkeypatch, verb, kind, where):
    """A redesign ruling over 300 characters was refused, and written again shorter, 10 times in one run (2026-12-13)."""
    monkeypatch.setattr(board, "pr_facts", lambda number, cwd, repo: {"head": "abc123"})
    b(run, "add", "work", "--class", "build", "--seat", "orchestrator")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent1") == 0
    text = "x" * 200 + f" sk-ant-api03-{'A' * 40} " + "y" * 200
    seat = ["--seat", "orchestrator"]
    argv = {
        "before the verb": [*seat, verb, "T1", kind, text],
        "after the verb": [verb, *seat, "T1", kind, text],
        "after the arguments": [verb, "T1", kind, text, *seat],
    }[where]
    assert b(run, *argv) == 0
    row = [e for e in board.read_events(run)[0] if e["op"] == verb][-1]["text"]
    head, path = row.split(" … full text: ")
    whole = Path(path).read_text()
    assert f"{kind}: {'x' * 200}" in head and Path(path).parent == run / "notes"
    assert whole.startswith("x" * 200) and whole.endswith("y" * 200 + "\n")
    assert "A" * 40 not in row and "A" * 40 not in whole  # hidden in the file as on the row


@pytest.mark.parametrize("where", [0, 1, 4], ids=["before the verb", "after the verb", "after the arguments"])
def test_from_the_second_redesign_of_a_pr_on_the_ruling_says_to_take_the_part_out(run, monkeypatch, capsys, where):
    """Pre-PR and post-PR redesign rulings share one attempt count; reopening for a new PR resets it."""
    monkeypatch.setattr(board, "pr_facts", lambda number, cwd, repo: {"head": "abc123"})
    b(run, "add", "work", "--class", "build", "--seat", "orchestrator")
    b(run, "add", "work 2", "--class", "build", "--seat", "orchestrator")

    def ruling(tid: str) -> str:
        argv = ["ruling", tid, "redesign", "one lock"]
        capsys.readouterr()
        assert b(run, *argv[:where], "--seat", "orchestrator", *argv[where:]) == 0
        return capsys.readouterr().out

    def plain(tid: str) -> str:
        return f"{tid}: redesign ruling recorded; the findings count starts again\n"

    # Pre-PR: 1st is plain, 2nd triggers the narrowing directive even before a PR opens.
    assert ruling("T1") == plain("T1")
    said = ruling("T1")
    assert said.startswith(plain("T1")) and "redesign 2 on this ticket: name the part the findings are in and take it out" in said

    # One pre-PR ruling + one post-PR ruling on the same attempt counts as redesign 2.
    assert ruling("T2") == plain("T2")
    b(run, "take", "T2", "--seat", "agent1")
    assert b(run, "put", "T2", "--pr", "7", "--seat", "agent1") == 0
    for n in (2, 3):
        said = ruling("T2")
        assert said.startswith(plain("T2")) and f"redesign {n} on this PR: name the part the findings are in and take it out" in said

    # Reopening and moving to a new PR resets the attempt count.
    b(run, "reopen", "T2", "more to do", "--seat", "orchestrator")
    b(run, "take", "T2", "--seat", "agent1")
    assert b(run, "put", "T2", "--pr", "8", "--seat", "agent1") == 0
    assert ruling("T2") == plain("T2")
    for n in (2, 3):
        said = ruling("T2")
        assert said.startswith(plain("T2")) and f"redesign {n} on this PR: name the part the findings are in and take it out" in said


@pytest.mark.parametrize("verb", ["put", "done"])
def test_a_long_put_or_done_note_keeps_its_full_text_in_a_file(run, monkeypatch, verb):
    monkeypatch.setattr(board, "pr_facts", lambda number, cwd, repo: {"head": "abc123"})
    b(run, "add", "work", "--class", "research", "--seat", "orchestrator")
    b(run, "take", "T1", "--seat", "agent1")
    text = "x" * 200 + f" sk-ant-api03-{'A' * 40} " + "y" * 200
    argv = ["put", "T1", text, "--pr", "7"] if verb == "put" else ["done", "T1", text]
    assert b(run, *argv, "--seat", "agent1") == 0
    row = [e for e in board.read_events(run)[0] if e["op"] in ("note", "put", "done") and e.get("text")][-1]["text"]
    head, path = row.split(" … full text: ")
    whole = Path(path).read_text()
    assert head.startswith("x" * 200) and Path(path).parent == run / "notes"
    assert whole.startswith("x" * 200) and whole.endswith("y" * 200 + "\n") and "A" * 40 not in whole


def test_take_refuses_a_carried_ticket_whose_spec_is_gone(run, tmp_path, monkeypatch, capsys):
    spec = tmp_path / "spec.md"
    spec.write_text("# spec\n")
    # added as runs before the spec's text was kept recorded it: its path only
    board.change(run, lambda _: [board.event("user", "add", "T1", title="one", spec=str(spec))])
    spec.unlink()
    assert b(run, "take", "T1", "--seat", "agent1") == 0  # added in this run: its seat writes it again
    b(run, "drop", "T1", "back", "--seat", "agent1")
    monkeypatch.setattr(board, "ours", lambda e, run_id: False)  # every event from an earlier run
    capsys.readouterr()
    assert b(run, "take", "T1", "--seat", "agent1") == 1
    err = capsys.readouterr().err
    assert "T1 was carried from an earlier run and its spec is gone" in err
    assert "board note T1 --spec PATH" in err
    assert "--worktree" not in err
    again = tmp_path / "again.md"
    again.write_text("# spec, again\n")
    assert b(run, "note", "T1", "--spec", str(again), "--seat", "orchestrator") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["spec"] == str(again.resolve())


def carried(monkeypatch):
    """Every ticket was added in an earlier run, on a machine that is gone."""
    monkeypatch.setattr(board, "ours", lambda e, run_id: e["op"] != "add")


def test_a_re_spec_to_an_unreadable_file_drops_the_old_text(run, tmp_path, monkeypatch, capsys):
    spec = tmp_path / "spec.md"
    spec.write_text("# old requirements\n")
    b(run, "add", "one", "--spec", str(spec), "--seat", "user")
    gone = tmp_path / "new.md"
    gone.write_text("")  # empty: no text to keep
    assert b(run, "note", "T1", "--spec", str(gone), "--seat", "orchestrator") == 0
    gone.unlink()
    carried(monkeypatch)
    capsys.readouterr()
    assert b(run, "take", "T1", "--seat", "agent1") == 1  # refused, not given the old spec's text
    assert "board note T1 --spec PATH" in capsys.readouterr().err


def test_a_carried_ticket_whose_spec_is_gone_gets_it_back_from_its_kept_text(run, tmp_path, monkeypatch, capsys):
    spec = tmp_path / "spec.md"
    spec.write_text("# Fix the picker\nRead the roster first.\n")
    b(run, "add", "one", "--spec", str(spec), "--seat", "user")
    spec.unlink()
    carried(monkeypatch)
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    back = run / "plans" / "issues" / "T1.md"
    assert back.read_text() == "# Fix the picker\nRead the roster first.\n"
    assert tickets(run)["T1"]["spec"] == str(back.resolve())
    assert f"spec: {back.resolve()}" in capsys.readouterr().out


def test_a_carried_ticket_whose_worktree_is_gone_is_taken_with_the_line_to_make_it_again(run, tmp_path, monkeypatch, capsys):
    gone = tmp_path / "wt" / "T1"
    b(run, "add", "one", "--branch", "eq/T1", "--worktree", str(gone), "--seat", "user")
    carried(monkeypatch)
    capsys.readouterr()
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith(f"run first: git worktree add {gone.resolve()} eq/T1,")
    assert tickets(run)["T1"]["worktree"] is None and tickets(run)["T1"]["branch"] == "eq/T1"


def test_a_carried_ticket_with_no_branch_is_refused_when_its_worktree_is_gone(run, tmp_path, monkeypatch, capsys):
    b(run, "add", "one", "--worktree", str(tmp_path / "gone"), "--seat", "user")
    carried(monkeypatch)
    assert b(run, "take", "T1", "--seat", "agent1") == 1
    err = capsys.readouterr().err
    assert "its worktree is gone" in err
    [told] = re.findall(r"`board (note T1 [^`]*--branch) BRANCH`", err)  # and it works as printed
    assert b(run, *shlex.split(told), "work", "--seat", "orchestrator") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert 'board note T1 --worktree ""' in err
    assert "--spec PATH" not in err


def test_a_specs_secrets_stay_out_of_the_record_and_the_text_written_back(run, tmp_path, monkeypatch):
    key = f"sk-ant-api03-{'A' * 40}"
    spec = tmp_path / "spec.md"
    spec.write_text(f"# spec\nuse {key} for the call\n")
    b(run, "add", "one", "--spec", str(spec), "--seat", "user")
    added = next(e for e in board.read_events(run)[0] if e["op"] == "add")
    assert key not in added["spec_text"] and "[secret hidden]" in added["spec_text"]
    spec.unlink()
    carried(monkeypatch)
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert key not in (run / "plans" / "issues" / "T1.md").read_text()


def test_only_the_orchestrator_or_the_person_re_specs_a_ticket(run, tmp_path, capsys):
    spec = tmp_path / "new.md"
    spec.write_text("# new\n")
    b(run, "add", "one", "--seat", "user")
    assert b(run, "note", "T1", "--spec", str(spec), "--seat", "agent1") == 1
    assert "only the orchestrator or" in capsys.readouterr().err and tickets(run)["T1"]["spec"] is None
    assert b(run, "note", "T1", "--spec", str(spec), "--seat", "orchestrator") == 0
    assert b(run, "note", "T1", "and again", "--spec", str(spec), "--seat", "user") == 0
    t = tickets(run)["T1"]
    assert t["spec"] == str(spec.resolve()) and t["spec_text"] == "# new\n"
    assert b(run, "note", "T1", "--seat", "agent1") == 2  # neither a line nor a spec


@pytest.mark.parametrize(
    "argv",
    [
        ["--seat", "orchestrator", "--run", "R", "note", "T1", "--spec", "S"],
        ["note", "T1", "--spec", "S", "--seat", "orchestrator", "--run", "R"],
        ["--seat", "orchestrator", "note", "--spec", "S", "T1", "--run", "R"],
        ["--run", "R", "note", "--seat", "orchestrator", "T1", "--spec", "S"],
        ["note", "T1", "--seat", "orchestrator", "--run", "R", "--spec", "S"],
    ],
)
def test_note_spec_takes_its_options_in_every_order(run, tmp_path, argv):
    spec = tmp_path / "new.md"
    spec.write_text("# new\n")
    b(run, "add", "one", "--seat", "user")
    argv = [{"R": str(run), "S": str(spec)}.get(a, a) for a in argv]
    assert board.main(argv) == 0
    assert tickets(run)["T1"]["spec"] == str(spec.resolve())


def test_a_seat_is_shown_the_kinds_it_repeated_this_run(run):
    def called(seat: str, kind: str, what: str, run_id: str = "r2", fix: str = "run it") -> dict:
        return board.event("checker", "mistake", board.NO_TICKET, for_seat=seat, kind=kind, what=what, fix=fix, quote="q") | {"run_id": run_id}

    events = [
        called("agent1", "skipped-check", "no lint", run_id="r1"),  # an earlier run's: not this run's repeat
        called("agent1", "untested-claim", "said tests pass"),
        called("agent1", "untested-claim", "said it ran"),
        called("agent4", "queued-as-sent", "said delivered"),
        called("agent4", "queued-as-sent", "said sent"),
        called("agent1", "skipped-check", "no lint"),
        called("agent1", "unread-skill", "skipped it"),
        called("agent1", "unread-skill", "skipped it again", fix=""),  # the checker may leave the fix empty
    ]
    mine = board.lessons([{k: v for k, v in e.items() if v != ""} for e in events], "agent1", "r2")  # as event() records it
    assert mine[-1] == ("yours this run: untested-claim (2 times): said it ran Instead: run it; "
                        "unread-skill (2 times): skipped it again Instead:")
    assert not any(ln.startswith("yours this run") for ln in board.lessons(events, "agent2", "r2"))


def test_a_handoff_keeps_600_characters_on_its_row_and_a_note_300(run, capsys):
    long = "found " * 75  # 449 characters once stripped
    b(run, "add", "work", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "handoff", "T1", long, "--seat", "agent1") == 0
    assert b(run, "note", "T1", long, "--seat", "agent1") == 0
    rows = {e["op"]: e["text"] for e in board.read_events(run)[0] if e["op"] in ("handoff", "note")}
    assert rows["handoff"] == long.strip() and " … full text: " in rows["note"]  # the row outlives the lane
    assert b(run, "handoff", "T1", "y" * 700, "--seat", "agent1") == 0  # past 600 it is kept, never refused
    capsys.readouterr()
    assert b(run, "--seat", "user", "drop", "T1", "z" * 301) == 2
    err = capsys.readouterr().err
    assert "shorten it to what was found" in err and "put the detail in a file" not in err


NOT_LISTED = "PR {} is not on T1, so nobody is told of its review. If it is this ticket's: `board note T1 \"PR open\" --pr {}`"


@pytest.fixture
def held(run, capsys):
    """T1, taken by agent1, with no PR."""
    b(run, "add", "work", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    capsys.readouterr()
    return run


@pytest.mark.parametrize("verb", ["note", "handoff"])
@pytest.mark.parametrize("text,number", [
    ("PR B is open: 38, head 1a2b3c4d5; waits", 38),
    ("pushed; #36 open at 1a2b3c4d5", 36),
    ("PR 62 open at 1a2b3c4d5, waits for its first review", 62),
    ("PR 2 is open: https://github.com/owner/repo/pull/31 at 1a2b3c4", 31),
    ("PR 1 is open as PR 39 at 1a2b3c4d5", 39),
    ("Opened PR 12. Next: the review", 12),
    ("tests pass; " * 60 + "PR 12 is open", 12),  # past what the row keeps
])  # fmt: skip
def test_a_note_that_calls_a_pr_open_the_ticket_does_not_have_says_how_to_record_it(held, capsys, verb, text, number):
    assert b(held, verb, "T1", text, "--seat", "agent1") == 0
    out = capsys.readouterr().out
    assert NOT_LISTED.format(number, number) in out and "A second PR needs a ticket of its own" in out
    assert tickets(held)["T1"]["pr"] is None  # it says so, and records nothing


@pytest.mark.parametrize("text", [
    "PR open at 1234567",  # a commit id
    "PR 12 has 2 open threads", "PR 12 is not open yet", "waits for PR 12", "next: open the PR",
])  # fmt: skip
def test_a_note_that_calls_no_numbered_pr_open_says_nothing_more(held, capsys, text):
    assert b(held, "note", "T1", text, "--seat", "agent1") == 0
    assert "is not on T1" not in capsys.readouterr().out


def test_a_pr_the_ticket_has_gets_no_reminder_and_a_second_one_does(held, capsys):
    assert b(held, "note", "T1", "PR 11 is open", "--pr", "11", "--seat", "agent1") == 0
    assert b(held, "note", "T1", "PR 11 is open", "--seat", "agent1") == 0
    assert b(held, "handoff", "T1", "PR 12 open, base is #11", "--seat", "agent1") == 0
    assert "is not on T1" not in capsys.readouterr().out
    assert b(held, "note", "T1", "PR 11 is done. PR 12 is open", "--seat", "agent1") == 0
    assert NOT_LISTED.format(12, 12) in capsys.readouterr().out


@pytest.mark.parametrize("pos", [["--pr", "12", "T1", "PR 12 is open"], ["T1", "--pr", "12", "PR 12 is open"], ["T1", "PR 12 is open", "--pr", "12"]])
@pytest.mark.parametrize("order", ORDERS)
def test_a_note_that_records_its_pr_gets_no_reminder_in_any_order(held, capsys, order, pos):
    assert board.main(ORDERS[order]("note", pos, ["--seat", "agent1"], ["--run", str(held)])) == 0
    assert "is not on T1" not in capsys.readouterr().out
    assert tickets(held)["T1"]["pr"] == 12


@pytest.mark.parametrize("order", ORDERS)
def test_a_handoff_with_no_text_prints_the_tickets_last_one(held, capsys, order):
    show = ORDERS[order]("handoff", ["T1"], ["--seat", "agent1"], ["--run", str(held)])
    assert board.main(show) == 0
    assert capsys.readouterr().out == "T1: no handoff yet\n"
    b(held, "handoff", "T1", "half done; tests left", "--seat", "agent1")
    before = len(board.read_events(held)[0])
    capsys.readouterr()
    assert board.main(show) == 0
    assert capsys.readouterr().out.endswith("agent1: half done; tests left\n")
    assert len(board.read_events(held)[0]) == before  # it only reads
    assert b(held, "handoff", "T1", "", "--seat", "agent1") == 2
    assert b(held, "handoff", "T9") == 2


def test_the_reminder_shows_no_secret_of_the_note(held, capsys):
    key = "ghp_" + "a1B2" * 9
    assert b(held, "note", "T1", f"PR 12 is open, key {key}", "--seat", "agent1") == 0
    out = capsys.readouterr().out
    assert NOT_LISTED.format(12, 12) in out and key not in out


@pytest.fixture
def cleanup_tree(run, tmp_path, monkeypatch):
    repo, tree = tmp_path / "repo", tmp_path / "work tree"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "file").write_text("base")
    git(repo, "add", "file")
    git(repo, "commit", "-qm", "base")
    git(repo, "worktree", "add", "-qb", "feature", str(tree))
    monkeypatch.chdir(repo)
    monkeypatch.delenv("GH_REPO", raising=False)
    assert b(run, "add", "a", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "note", "T1", "checkout", "--worktree", str(tree), "--seat", "agent1") == 0
    assert b(run, "put", "T1", "--pr", "10", "--seat", "agent1") == 0
    head = git(tree, "rev-parse", "HEAD").strip()
    monkeypatch.setattr(board, "pr_facts", lambda *a: {
        "merged": True, "rounds": 0, "lines": 1, "head": head, "branch": "feature",
    })
    return tree


@pytest.mark.parametrize("first", ["done", "outcome"])
def test_worktree_rm_only_after_merge_and_done(run, cleanup_tree, first, capsys):
    tree = cleanup_tree
    actions = {"done": ("done", "T1", "--seat", "user"), "outcome": ("outcome", "T1", "--seat", "orchestrator")}
    assert b(run, *actions.pop(first)) == 0
    assert "worktree-rm" not in capsys.readouterr().out
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1
    assert "the orchestrator runs `board worktree-rm" not in capsys.readouterr().err  # its turn is not the reason
    assert b(run, *next(iter(actions.values()))) == 0
    reminder = capsys.readouterr().out
    assert "agent1" in reminder and "board worktree-rm T1" in reminder
    assert "Report only a tree you kept" in reminder and "confirm" not in reminder
    assert tree.exists()
    assert b(run, "worktree-rm", "T1", "--seat", "agent4") == 1
    err = capsys.readouterr().err  # it names who may
    assert "only its owner or the orchestrator can remove" in err and "the orchestrator runs `board worktree-rm T1`" in err
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert not tree.exists()
    assert tickets(run)["T1"]["worktree"] is None
    assert str(tree) not in git(Path.cwd(), "worktree", "list", "--porcelain")
    assert git(Path.cwd(), "rev-parse", "feature") == git(Path.cwd(), "rev-parse", "HEAD")


@pytest.mark.parametrize("seat", ["agent1", "orchestrator"])
def test_worktree_rm_of_a_merged_ticket_that_is_not_done_names_board_done(run, cleanup_tree, seat, capsys):
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    capsys.readouterr()
    assert b(run, "worktree-rm", "T1", "--seat", "agent4") == 1
    err = capsys.readouterr().err
    assert "only its owner or the orchestrator can remove" in err and "board done" not in err
    for argv in (("--seat", seat, "worktree-rm", "T1"), ("worktree-rm", "T1", "--seat", seat)):
        assert b(run, *argv) == 1
        assert "T1 is not done: nothing removed. First: `board done T1`" in capsys.readouterr().err
    assert cleanup_tree.exists() and tickets(run)["T1"]["worktree"]
    assert b(run, "ran", "T1", "--seat", "agent1", "--", "true") == 0
    assert b(run, "done", "T1", "--seat", seat) == 0
    assert b(run, "worktree-rm", "T1", "--seat", seat) == 0
    assert not cleanup_tree.exists()


def test_ready_names_the_graphql_rate_limit_and_its_reset_time(run, tmp_path, monkeypatch, capsys):
    gh = tmp_path / "gh"
    gh.write_text("""#!/bin/sh
for a in "$@"; do
  if [ "$a" = "--include" ]; then
    printf 'HTTP/2.0 200 OK\\r\\nx-ratelimit-remaining: 0\\r\\nx-ratelimit-reset: 1797984900\\r\\n\\r\\n'
  fi
done
echo 'GraphQL: API rate limit already exceeded for user ID 1.' >&2
exit 1
""")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    capsys.readouterr()
    assert b(run, "ready", "123") == 2
    err = capsys.readouterr().err
    assert "GitHub GraphQL rate limit is used up" in err
    assert "2026-12-23 00:15:00 UTC" in err


def test_gh_graphql_parses_the_body_after_crlf_headers(tmp_path, monkeypatch):
    gh = tmp_path / "gh"
    gh.write_text("""#!/bin/sh
printf 'HTTP/2.0 200 OK\\r\\nx-test: 1\\r\\n\\r\\n{"data":{"ok":true}}\\r\\n'
""")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    assert board.gh_graphql({"number": 1}, None, "owner/repo") == {"data": {"ok": True}}


def test_ready_ignores_rate_limit_words_in_pr_data_on_a_gh_error(run, tmp_path, monkeypatch, capsys):
    gh = tmp_path / "gh"
    gh.write_text("""#!/bin/sh
printf 'HTTP/2.0 200 OK\\r\\nx-ratelimit-remaining: 100\\r\\nx-ratelimit-reset: 1797984900\\r\\n\\r\\n'
printf '{"errors":[{"message":"Resource not accessible"}],"data":{"comment":"rate limit"}}'
echo 'GraphQL: Resource not accessible' >&2
exit 1
""")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    capsys.readouterr()
    assert b(run, "ready", "123") == 2
    err = capsys.readouterr().err
    assert "Resource not accessible" in err and "rate limit is used up" not in err


def test_ready_passes_through_a_secondary_rate_limit_with_retry_after(run, tmp_path, monkeypatch, capsys):
    gh = tmp_path / "gh"
    gh.write_text("""#!/bin/sh
printf 'HTTP/2.0 200 OK\\r\\nx-ratelimit-remaining: 4999\\r\\nx-ratelimit-reset: 1797984900\\r\\nretry-after: 60\\r\\n\\r\\n'
echo 'GraphQL: You have exceeded a secondary rate limit. Please wait a few minutes before you try again.' >&2
exit 1
""")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    capsys.readouterr()
    assert b(run, "ready", "123") == 2
    err = capsys.readouterr().err
    assert "secondary rate limit" in err and "Retry-After: 60" in err and "used up" not in err


@pytest.mark.parametrize("dirty", [False, True], ids=["clean", "dirty"])
def test_the_orchestrator_removes_an_inherited_merged_tree_only_when_clean(run, cleanup_tree, monkeypatch, dirty):
    """Trees from the run before were refused 17 times while the lane ran out of disk (2026-12-19)."""
    tree = cleanup_tree
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    monkeypatch.setattr(board, "ours", lambda e, run_id: False)  # all of it was recorded in an earlier run
    if dirty:
        (tree / "file").write_text("changed")
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1  # its creator, in a later run
    assert b(run, "worktree-rm", "T1", "--seat", "agent4") == 1
    assert b(run, "worktree-rm", "T1", "--seat", "orchestrator") == int(dirty)
    assert tree.exists() is dirty
    assert (tickets(run)["T1"]["worktree"] is None) is not dirty


@pytest.mark.parametrize("handed", [False, True])
def test_the_orchestrator_keeps_an_inherited_tree_a_server_from_its_run_still_works_in(run, cleanup_tree, monkeypatch, tmp_path, handed):
    tree = cleanup_tree
    if handed:  # agent1 started the server, then the ticket went to agent4
        assert b(run, "reopen", "T1", "handover", "--seat", "user") == 0
        assert b(run, "take", "T1", "--seat", "agent4") == 0
        assert b(run, "put", "T1", "--seat", "agent4") == 0
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    monkeypatch.setattr(board, "ours", lambda e, run_id: False)  # all of it was recorded in an earlier run

    def output(argv):  # agent1's server from that run, listening, working in the tree
        if "-sTCP:LISTEN" in argv:
            return "41"
        if argv[0] == "lsof":
            return f"p41\ncnode\nfcwd\nn{tree}\n"
        return f"node x.js TEAM_SEAT=agent1 TEAM_RUN={tmp_path / 'earlier'}" if "eww" in argv else ""

    monkeypatch.setattr(board.holds, "output", output)
    assert b(run, "worktree-rm", "T1", "--seat", "orchestrator") == 1
    assert tree.exists()


@pytest.mark.parametrize("reason", ["untracked", "edits", "ahead", "branch", "shared", "locked", "inside", "redirect", "running", "reopened", "handed"])
def test_worktree_rm_preserves_other_work(run, cleanup_tree, reason, monkeypatch):
    tree = cleanup_tree
    owner = "agent1"
    if reason == "handed":
        assert b(run, "reopen", "T1", "handover", "--seat", "user") == 0
        owner = "agent4"
        assert b(run, "take", "T1", "--seat", owner) == 0
        assert b(run, "put", "T1", "--seat", owner) == 0
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    if reason == "untracked":
        git(tree, "config", "status.showUntrackedFiles", "no")
        (tree / "new").write_text("save")
    elif reason == "edits":
        (tree / "file").write_text("changed")
    elif reason == "ahead":
        git(tree, "commit", "--allow-empty", "-qm", "local")
    elif reason == "branch":
        git(tree, "switch", "-qc", "other")
    elif reason == "shared":
        assert b(run, "add", "b", "--worktree", str(tree), "--seat", "user") == 0
    elif reason == "locked":
        git(tree, "worktree", "lock", str(tree))
    elif reason == "inside":
        monkeypatch.chdir(tree)
    elif reason == "redirect":
        monkeypatch.setenv("GIT_INDEX_FILE", str(tree / "other-index"))
    elif reason == "running":
        monkeypatch.setattr(board.holds, "left_running", lambda *a: ["server"])
    elif reason == "reopened":
        assert b(run, "reopen", "T1", "more", "--seat", "user") == 0
        assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "worktree-rm", "T1", "--seat", owner) == 1
    assert (tree / "file").is_file()


@pytest.mark.parametrize("command", [("bg",), ("ran", "--bg")])
def test_worktree_rm_waits_for_detached_jobs_without_a_server(run, cleanup_tree, command, monkeypatch, tmp_path):
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    real = subprocess.Popen
    stub = tmp_path / "send.py"
    stub.write_text("")
    jobs = []

    def launch(argv, **kwargs):
        # Hold the real detached shell on a pipe so removal races neither a sleep nor its startup.
        argv[2] = argv[2].replace(str(SCRIPTS / "team.py"), str(stub))
        kwargs["stdin"] = subprocess.PIPE
        jobs.append(real(argv, **kwargs))
        return jobs[-1]

    with monkeypatch.context() as m:
        m.setattr(board.subprocess, "Popen", launch)
        assert b(run, "--seat", "agent1", *command, "T1", "--", "read line") == 0
    job, = jobs
    try:
        assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1
        assert cleanup_tree.is_dir() and job.poll() is None
    finally:
        job.communicate(b"done\n", timeout=10)
    assert job.returncode == 0
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0


@pytest.mark.parametrize("failure", ["views", "append"])
def test_worktree_rm_can_finish_the_receipt_after_a_store_failure(run, cleanup_tree, monkeypatch, failure):
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0

    def full(*args):
        raise board.BoardError("disk full")

    with monkeypatch.context() as m:
        if failure == "views":
            m.setattr(board, "views", full)
        else:
            m.setattr(board.store.FileStore, "append_events", full)
        assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 2
    assert not cleanup_tree.exists() and tickets(run)["T1"]["worktree"] == str(cleanup_tree)
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["worktree"] is None


def test_worktree_rm_never_releases_a_replacement_at_the_same_path(run, cleanup_tree):
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    git(Path.cwd(), "worktree", "remove", str(cleanup_tree))
    git(Path.cwd(), "worktree", "add", "-q", str(cleanup_tree), "feature")
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1
    assert cleanup_tree.is_dir()


def test_worktree_rm_allows_a_new_creator_after_a_recorded_removal(run, cleanup_tree):
    tree = cleanup_tree
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert b(run, "reopen", "T1", "more work", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent4") == 0
    git(Path.cwd(), "worktree", "add", "-q", str(tree), "feature")
    assert b(run, "note", "T1", "new checkout", "--worktree", str(tree), "--seat", "agent4") == 0
    assert b(run, "put", "T1", "--pr", "11", "--seat", "agent4") == 0
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert b(run, "worktree-rm", "T1", "--seat", "agent4") == 0
    assert not tree.exists()


def test_worktree_rm_waits_for_a_child_of_a_finished_foreground_run(run, cleanup_tree, tmp_path, monkeypatch):
    pid = tmp_path / "child.pid"
    monkeypatch.setenv("CHILD_PID", str(pid))
    assert b(run, "--seat", "agent1", "ran", "T1", "--", 'sleep 30 & echo $! > "$CHILD_PID"') == 0
    child = int(pid.read_text())
    try:
        assert b(run, "done", "T1", "--seat", "user") == 0
        assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
        assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1
        assert cleanup_tree.is_dir()
    finally:
        os.kill(child, 15)


@pytest.fixture
def no_pr_tree(run, tmp_path, monkeypatch):
    """agent1's clean tree for T1, a done ticket that never had a PR, at the remote's main."""
    repo, tree = tmp_path / "repo", tmp_path / "work tree"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    git(repo, "commit", "--allow-empty", "-qm", "base")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "worktree", "add", "-qb", "research", str(tree))
    monkeypatch.chdir(repo)
    assert b(run, "add", "a", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "note", "T1", "checkout", "--worktree", str(tree), "--seat", "agent1") == 0
    assert b(run, "put", "T1", "--done", "--seat", "agent1") == 0
    return tree


@pytest.mark.parametrize("argv", [
    ["--seat", "agent1", "worktree-rm", "T1"],
    ["worktree-rm", "--seat", "agent1", "T1"],
    ["worktree-rm", "T1", "--seat", "agent1"],
    ["worktree-rm", "T1", "--seat", "orchestrator"],
])
def test_worktree_rm_takes_the_tree_of_a_done_ticket_with_no_pr(run, no_pr_tree, argv):
    git(Path.cwd(), "commit", "--allow-empty", "-qm", "later")  # main moved on since
    git(Path.cwd(), "update-ref", "refs/remotes/origin/main", "HEAD")
    assert b(run, *argv) == 0
    assert not no_pr_tree.exists() and tickets(run)["T1"]["worktree"] is None
    assert git(Path.cwd(), "rev-parse", "research")  # the branch stays


def test_a_no_pr_tree_is_judged_by_the_default_branch_the_remote_names(run, no_pr_tree):
    git(no_pr_tree, "commit", "--allow-empty", "-qm", "on trunk")
    git(Path.cwd(), "update-ref", "refs/remotes/origin/trunk", "research")
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1
    git(Path.cwd(), "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0


@pytest.mark.parametrize("argv", [
    ["--seat", "agent4", "worktree-rm", "T2"],
    ["worktree-rm", "--seat", "agent4", "T2"],
    ["worktree-rm", "T2", "--seat", "agent4"],
    ["--seat", "orchestrator", "worktree-rm", "T2"],
    ["worktree-rm", "T2", "--seat", "orchestrator"],
])
def test_worktree_rm_removes_clean_detached_no_pr_tree_at_merged_outcome_head(run, cleanup_tree, tmp_path, monkeypatch, argv):
    repo = Path.cwd()
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(cleanup_tree, "commit", "--allow-empty", "-qm", "pr head")
    pr_head = git(cleanup_tree, "rev-parse", "HEAD").strip()
    monkeypatch.setattr(board, "pr_facts", lambda *a: {
        "merged": True, "rounds": 0, "lines": 1, "head": pr_head, "branch": "feature",
    })
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    qa_tree = tmp_path / "qa-detached"
    git(repo, "worktree", "add", "-q", "--detach", str(qa_tree), pr_head)
    assert b(run, "add", "qa check", "--seat", "user") == 0
    assert b(run, "take", "T2", "--seat", "agent4") == 0
    assert b(run, "note", "T2", "checkout", "--worktree", str(qa_tree), "--seat", "agent4") == 0
    assert b(run, "put", "T2", "--done", "--seat", "agent4") == 0
    assert b(run, *argv) == 0
    assert not qa_tree.exists() and tickets(run)["T2"]["worktree"] is None


@pytest.mark.parametrize("argv", [
    ["--seat", "agent1", "worktree-rm", "T1"],
    ["worktree-rm", "T1", "--seat", "agent1"],
])
def test_worktree_rm_removes_clean_detached_no_pr_tree_at_origin_ref(run, tmp_path, monkeypatch, argv):
    repo, tree = tmp_path / "repo", tmp_path / "detached"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    git(repo, "commit", "--allow-empty", "-qm", "base")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-qb", "side")
    git(repo, "commit", "--allow-empty", "-qm", "on remote branch")
    side_head = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "update-ref", "refs/remotes/origin/side", side_head)
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "-D", "side")
    git(repo, "worktree", "add", "-q", "--detach", str(tree), side_head)
    monkeypatch.chdir(repo)
    assert b(run, "add", "verify", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "note", "T1", "checkout", "--worktree", str(tree), "--seat", "agent1") == 0
    assert b(run, "put", "T1", "--done", "--seat", "agent1") == 0
    assert b(run, *argv) == 0
    assert not tree.exists() and tickets(run)["T1"]["worktree"] is None


@pytest.mark.parametrize("case", ["local_branch", "dirty_detached", "unpushed_detached"])
def test_worktree_rm_still_refuses_branched_dirty_or_unpushed_no_pr_trees(run, cleanup_tree, tmp_path, monkeypatch, capsys, case):
    repo = Path.cwd()
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(cleanup_tree, "commit", "--allow-empty", "-qm", "pr head")
    pr_head = git(cleanup_tree, "rev-parse", "HEAD").strip()
    monkeypatch.setattr(board, "pr_facts", lambda *a: {
        "merged": True, "rounds": 0, "lines": 1, "head": pr_head, "branch": "feature",
    })
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    tree = tmp_path / f"tree-{case}"
    if case == "local_branch":
        git(repo, "worktree", "add", "-qb", "local-qa", str(tree), pr_head)
    else:
        git(repo, "worktree", "add", "-q", "--detach", str(tree), pr_head)
    if case == "dirty_detached":
        (tree / "untracked").write_text("keep")
    elif case == "unpushed_detached":
        git(tree, "commit", "--allow-empty", "-qm", "local only")
    assert b(run, "add", "qa check", "--seat", "user") == 0
    assert b(run, "take", "T2", "--seat", "agent4") == 0
    assert b(run, "note", "T2", "checkout", "--worktree", str(tree), "--seat", "agent4") == 0
    assert b(run, "put", "T2", "--done", "--seat", "agent4") == 0
    capsys.readouterr()
    assert b(run, "worktree-rm", "T2", "--seat", "agent4") == 1
    assert tree.exists() and tickets(run)["T2"]["worktree"] == str(tree)


@pytest.mark.parametrize("argv", [
    ["--seat", "agent1", "worktree-rm", "T1"],
    ["worktree-rm", "--seat", "agent1", "T1"],
    ["worktree-rm", "T1", "--seat", "agent1"],
])
def test_worktree_rm_finds_the_checkout_of_a_repository_inside_another(run, cleanup_tree, tmp_path, monkeypatch, argv):
    git(tmp_path, "init", "-q", "-b", "main", str(tmp_path))  # the outer repository, with `repo` checked out inside it
    git(tmp_path, "commit", "--allow-empty", "-qm", "outer")
    inner = Path.cwd()
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    monkeypatch.chdir(tmp_path)
    assert b(run, *argv) == 0
    assert not cleanup_tree.exists() and tickets(run)["T1"]["worktree"] is None
    assert str(cleanup_tree) not in git(inner, "worktree", "list", "--porcelain")
    assert git(inner, "rev-parse", "feature")  # the branch stays


def test_worktree_rm_with_the_git_folder_kept_elsewhere(run, cleanup_tree, tmp_path):
    git(Path.cwd(), "init", "-q", "--separate-git-dir", str(tmp_path / "store"))
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert not cleanup_tree.exists() and tickets(run)["T1"]["worktree"] is None


def test_worktree_rm_of_a_tree_that_is_gone_needs_its_own_repository(run, cleanup_tree, tmp_path, monkeypatch):
    inner, other = Path.cwd(), tmp_path / "other"
    git(tmp_path, "init", "-q", "-b", "main", str(other))
    git(other, "commit", "--allow-empty", "-qm", "other")
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    git(inner, "worktree", "remove", str(cleanup_tree))
    recorded = len(board.read_events(run)[0])
    monkeypatch.chdir(other)
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1
    assert len(board.read_events(run)[0]) == recorded and tickets(run)["T1"]["worktree"] == str(cleanup_tree)
    monkeypatch.chdir(inner)
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0


@pytest.mark.parametrize(("reason", "why"), [
    ("open", "`board done T1`"), ("pr", "once PR 9 merges, the orchestrator runs `board outcome T1`"),
    ("ahead", "is not on the remote's default branch"), ("edits", "expected a clean checkout"), ("seat", "only its owner or the orchestrator can remove the registered tree after done and a merged outcome; the orchestrator runs `board worktree-rm T1`"),
    ("shared", "T2 still uses"), ("bg", "still in use by a board job"), ("server", "stop the servers"),
    ("locked", "must be an unlocked linked worktree"), ("inside", "from the root checkout"), ("handed", "keep the inherited worktree; you did not register it in this run; the orchestrator runs `board worktree-rm T1`"),
])
def test_worktree_rm_keeps_a_no_pr_tree_that_may_hold_work(run, no_pr_tree, monkeypatch, capsys, reason, why):
    tree, seat = no_pr_tree, "agent1"
    hold = contextlib.nullcontext()
    if reason in ("open", "handed"):
        assert b(run, "reopen", "T1", "more", "--seat", "user") == 0
    if reason == "pr":
        assert b(run, "note", "T1", "PR up", "--pr", "9", "--seat", "agent1") == 0
    elif reason == "ahead":
        git(tree, "commit", "--allow-empty", "-qm", "local")
    elif reason == "edits":
        (tree / "new").write_text("save")
    elif reason == "seat":
        seat = "agent4"
    elif reason == "shared":
        assert b(run, "add", "b", "--worktree", str(tree), "--seat", "user") == 0
    elif reason == "bg":
        hold = board.using_directory(tree)  # as a live `board bg` job holds it
    elif reason == "server":
        monkeypatch.setattr(board.holds, "left_running", lambda *a: ["41 node"])
    elif reason == "locked":
        git(tree, "worktree", "lock", str(tree))
    elif reason == "inside":
        monkeypatch.chdir(tree)
    elif reason == "handed":
        seat = "agent4"
        assert b(run, "take", "T1", "--seat", seat) == 0
        assert b(run, "put", "T1", "--done", "--seat", seat) == 0
    capsys.readouterr()
    with hold:
        assert b(run, "worktree-rm", "T1", "--seat", seat) == 1
    assert why in capsys.readouterr().err
    assert tree.exists()


def test_worktree_rm_of_a_tree_that_is_gone_says_so_and_of_none_refuses(run, no_pr_tree, capsys):
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    recorded = len(board.read_events(run)[0])
    capsys.readouterr()
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert "already removed" in capsys.readouterr().out and len(board.read_events(run)[0]) == recorded
    assert b(run, "add", "b", "--seat", "user") == 0
    assert b(run, "take", "T2", "--seat", "agent1") == 0
    assert b(run, "put", "T2", "--done", "--seat", "agent1") == 0
    assert b(run, "worktree-rm", "T2", "--seat", "agent1") == 1
    assert "T2 has no worktree" in capsys.readouterr().err


def test_worktree_rm_of_a_no_pr_tree_can_finish_its_receipt(run, no_pr_tree, monkeypatch):
    def full(*args):
        raise board.BoardError("disk full")

    with monkeypatch.context() as m:
        m.setattr(board.store.FileStore, "append_events", full)
        assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 2
    assert not no_pr_tree.exists() and tickets(run)["T1"]["worktree"] == str(no_pr_tree)
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["worktree"] is None


@pytest.mark.parametrize("files", [False, True], ids=["postgres", "files"])
def test_a_change_draws_the_page_only_for_a_run_kept_in_files(run, monkeypatch, files):
    drawn, views = [], board.views
    monkeypatch.setattr(board.store.FileStore, "writes_views", files)
    monkeypatch.setattr(board, "views", lambda *a: drawn.append(1) or views(*a))
    assert b(run, "add", "one", "--seat", "user") == 0
    assert bool(drawn) is files and "T1" in tickets(run)


def test_a_check_suite_github_returns_as_null_is_skipped():
    mine = {"app": {"slug": "bot"}, "matchingPullRequests": {"nodes": [{"number": 7}]}}
    assert board.of_pr([None, mine], 7) == [mine]
    assert board.app_suites([None, mine], "bot") == [mine]


def test_cookie_values_stay_out_of_checker_rows_and_old_warnings(run, monkeypatch):
    import minder

    quote = 'request > cOoKiE: sid=opaque; other=private\nnext line'
    proof = {"headers": {"SET-cookie": ["sid=opaque", "other=private"]}, "log": """'Cookie': 'sid=opaque; x=private'"""}
    proof["request"] = json.dumps(json.dumps({"Cookie": "sid=opaque"}))
    fields = dict(for_seat="agent1", kind="secret-shown", what="request failed", fix="remove headers",
                  quote=quote, proof=proof, text='-H "Set-Cookie: sid=opaque; x=private"')
    row = board.event("checker", "mistake", board.NO_TICKET, **fields)
    board.change(run, lambda _: [row])
    stored = board.read_events(run)[0]
    assert "opaque" not in str(stored) and "private" not in str(stored)
    assert stored[0]["quote"] == "request > cOoKiE: [secret hidden]\nnext line"
    old = row | fields
    events = [old, old, board.event("agent1", "answer", board.NO_TICKET, n=2) | {"text": quote},
              board.event("user", "wrong", board.NO_TICKET, n=1) | {"text": quote}]
    md, page = board.views(run, events)
    assert "opaque" not in md + page and "private" not in md + page
    first, second = board.every_mistake(events, struck=True)
    assert first["struck"] and second["answer"] and second["n"] == 2
    assert "opaque" not in str((first, second)) and "private" not in str((first, second))
    sent = []
    monkeypatch.setattr(board, "read_events", lambda _: (events, []))
    monkeypatch.setattr(minder, "send", lambda r, to, text, by: sent.append(text))
    minder.tell(run)
    assert len(sent) == 1 and "mistake 2" in sent[0] and "opaque" not in sent[0] and "private" not in sent[0]


def test_an_old_events_secret_stays_out_of_every_board_output(run, capsys):
    assert b(run, "add", "login", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    key = "ghp_" + "a1" * 18  # a key and a cookie, in events written before either was hidden
    said = f"curl -H 'Cookie: sid=opaque41; x=private42' -H 'Authorization: {key}' failed"
    old = [board.event("agent1", "note", "T1") | {"text": said},
           board.event("agent1", "block", "T1") | {"text": "is " + said + "?", "keep": True, "human": True}]
    with (run / "tickets.jsonl").open("a") as f:
        f.writelines(json.dumps(e) + "\n" for e in old)
    events = board.read_events(run)[0]
    md, page = board.views(run, events)
    assert b(run, "show", "T1") == 0
    shown = md + page + capsys.readouterr().out + str(board.alerts(board.board_view(run, events)))
    assert "failed" in shown and "opaque41" not in shown and "private42" not in shown and key not in shown


@pytest.mark.parametrize("verb", ["put", "note"])
@pytest.mark.parametrize("order", [
    "seat verb ticket pr", "seat verb pr ticket", "verb seat ticket pr", "verb seat pr ticket",
    "verb ticket seat pr", "verb ticket pr seat", "verb pr seat ticket", "verb pr ticket seat",
])
def test_review_warns_only_for_stale_proof(run, monkeypatch, capsys, verb, order):
    assert b(run, "add", "change", "--seat", "user") == 0
    seat = ["--seat", "agent1"]
    calls = []
    monkeypatch.setattr(board.holds, "left_running", lambda *args: [])
    monkeypatch.setattr(board, "ask", lambda argv: calls.append(argv) or "abc123\n" if "rev-parse" in argv else None)
    for head, dirty, warn in [("def456", False, True), ("abc123", True, True), ("abc123", False, False)]:
        if tickets(run)["T1"]["state"] == "review":
            assert b(run, "reopen", "T1", "edit", *seat) == 0
        assert b(run, "take", "T1", *seat) == 0
        assert b(run, "note", "T1", "here", "--worktree", str(run), *seat) == 0
        board.change(run, lambda _: [board.event("agent1", "ran", "T1", text="ran `true`: exit 0", code=0, head=head, dirty=dirty)])
        parts = {"verb": [verb], "ticket": ["T1", "review"], "pr": ["--pr", "7"], "seat": seat}
        args = [word for part in order.split() for word in parts[part]]
        before = len(board.read_events(run)[0])
        capsys.readouterr()
        assert b(run, *args) == 0
        assert ("board ran T1" in capsys.readouterr().err) == warn
        assert [e["op"] for e in board.read_events(run)[0][before:]] == (["put", "note"] if verb == "note" else ["put"])
        assert calls.pop() == ["git", "-C", str(run.resolve()), "rev-parse", "HEAD"]


@pytest.mark.parametrize("case", ["qa", "research", "missing", "unreadable", "absent", "other"])
@pytest.mark.parametrize("verb", ["put", "note"])
def test_review_skips_unavailable_or_exempt_proof(run, monkeypatch, capsys, case, verb):
    cls = ["--class", case] if case in board.NOT_RUN else []
    assert b(run, "add", "change", *cls, "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    wt = run / "gone" if case == "missing" else run
    monkeypatch.setattr(board.holds, "left_running", lambda *args: [])
    assert b(run, "note", "T1", "here", "--worktree", str(wt), "--seat", "agent1") == 0
    if case != "absent":
        board.change(run, lambda _: [board.event("agent1", "ran", "T1", text="ran `true`: exit 0", code=0, head="def456")])
    calls = []
    monkeypatch.setattr(board, "ask", lambda argv: calls.append(argv) if "rev-parse" in argv else None)
    capsys.readouterr()
    seat = "agent4" if case == "other" else "agent1"
    assert b(run, verb, "T1", "review", "--seat", seat, "--pr", "7") == int(case == "other" and verb == "put")
    assert "board ran" not in capsys.readouterr().err
    assert len(calls) == int(case == "unreadable")


@pytest.mark.parametrize("in_scratch", [True, False], ids=["in-scratch", "outside-scratch"])
@pytest.mark.parametrize("argv_tpl", [
    ["--seat", "agent1", "worktree-rm", "T1"],
    ["worktree-rm", "--seat", "agent1", "T1"],
    ["worktree-rm", "T1", "--seat", "agent1"],
    ["worktree-rm", "T1", "--seat", "orchestrator"],
])
def test_worktree_rm_diagnoses_standalone_clone_across_option_orders(
    run, tmp_path, monkeypatch, capsys, in_scratch, argv_tpl
):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    clone = (home / ".cache" / "T1" / "clone") if in_scratch else (tmp_path / "standalone")
    clone.parent.mkdir(parents=True, exist_ok=True)
    git(tmp_path, "init", "-q", "-b", "feature", str(clone))
    (clone / "file").write_text("hi\n")
    git(clone, "add", "file")
    git(clone, "commit", "-qm", "change")
    head = git(clone, "rev-parse", "HEAD").strip()
    assert (clone / ".git").is_dir()
    monkeypatch.setattr(board, "pr_facts", lambda *a: {
        "merged": True, "rounds": 0, "lines": 1, "head": head, "branch": "feature",
    })
    assert b(run, "add", "standalone work", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "note", "T1", "cloned", "--worktree", str(clone), "--seat", "agent1") == 0
    assert b(run, "ran", "T1", "--seat", "agent1", "--", "true") == 0
    assert b(run, "put", "T1", "--pr", "10", "--seat", "agent1") == 0
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    capsys.readouterr()

    # Non-owner still gets the ownership refusal.
    assert b(run, "worktree-rm", "T1", "--seat", "agent4") == 1
    assert "only its owner or the orchestrator can remove" in capsys.readouterr().err

    # Owner or orchestrator gets a clear standalone-clone diagnosis, naming board scratch-rm when under $HOME/.cache/<id>.
    assert b(run, *argv_tpl) == 1
    err = capsys.readouterr().err
    assert "standalone clone" in err
    assert ("board scratch-rm T1" in err) is in_scratch
    assert clone.is_dir()


def test_worktree_rm_releases_board_lock_during_removal_and_blocks_note_on_that_path(
    run, cleanup_tree, monkeypatch, capsys
):
    tree = cleanup_tree
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert b(run, "add", "other ticket", "--seat", "user") == 0
    assert b(run, "take", "T2", "--seat", "agent4") == 0
    monkeypatch.setenv("BOARD_LOCK_WAIT", "0.2")

    real_git = board.git
    observed = {}

    def spy_git(cwd, *args):
        if args[:2] == ("worktree", "remove"):
            # While git worktree remove runs, locked(run) must NOT be held so other tickets' notes succeed.
            observed["other_note"] = b(run, "note", "T2", "concurrent note", "--seat", "agent4")
            capsys.readouterr()
            # Attaching the removing worktree via board note --worktree must be refused by the directory lock.
            observed["attach_rc"] = b(run, "note", "T2", "attach removing tree", "--worktree", str(tree), "--seat", "agent4")
            observed["attach_err"] = capsys.readouterr().err
        return real_git(cwd, *args)

    monkeypatch.setattr(board, "git", spy_git)
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert observed["other_note"] == 0
    assert observed["attach_rc"] == 1
    assert "still in use" in observed["attach_err"]
    assert not tree.exists()
    assert tickets(run)["T1"]["worktree"] is None
    assert tickets(run)["T2"]["worktree"] is None
    assert any(e.get("text") == "concurrent note" for e in board.read_events(run)[0] if e["id"] == "T2")


def test_worktree_rm_blocks_reopen_during_removal_and_allows_reopen_during_shared_lock(
    run, cleanup_tree, monkeypatch, capsys
):
    tree = cleanup_tree
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0

    # A shared directory lock (board bg / board ran) must NOT block board reopen.
    with board.using_directory(tree, removing=False):
        assert b(run, "reopen", "T1", "edit", "--seat", "orchestrator") == 0
    assert tickets(run)["T1"]["state"] == "open"
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "put", "T1", "--pr", "10", "--seat", "agent1") == 0
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0

    # While worktree-rm holds the exclusive directory lock, board reopen must be refused.
    real_git = board.git
    observed = {}

    def spy_git(cwd, *args):
        if args[:2] == ("worktree", "remove"):
            capsys.readouterr()
            observed["reopen_rc"] = b(run, "reopen", "T1", "late reopen", "--seat", "orchestrator")
            observed["reopen_err"] = capsys.readouterr().err
        return real_git(cwd, *args)

    monkeypatch.setattr(board, "git", spy_git)
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert observed["reopen_rc"] == 1
    assert "still in use" in observed["reopen_err"]
    assert tickets(run)["T1"]["state"] == "done"
    assert tickets(run)["T1"]["worktree"] is None
    assert not tree.exists()


def test_worktree_rm_refuses_if_worktree_switches_before_post_lock_check(
    run, tmp_path, monkeypatch, capsys
):
    remote, repo = tmp_path / "remote.git", tmp_path / "repo"
    tree1, tree2 = tmp_path / "wt1", tmp_path / "wt2"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "file").write_text("base\n")
    git(repo, "add", "file")
    git(repo, "commit", "-qm", "base")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "-u", "origin", "main")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(repo, "worktree", "add", "-qb", "b1", str(tree1))
    git(repo, "worktree", "add", "-qb", "b2", str(tree2))
    monkeypatch.chdir(repo)
    assert b(run, "add", "no pr work", "--seat", "user") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "note", "T1", "wt1", "--worktree", str(tree1), "--seat", "agent1") == 0
    assert b(run, "done", "T1", "--seat", "user") == 0

    real_using = board.using_directory
    switched = []

    @contextlib.contextmanager
    def spy_using(path, *, removing=False):
        with real_using(path, removing=removing) as fd:
            if removing and not switched:
                switched.append(True)
                assert b(run, "note", "T1", "switch to wt2", "--worktree", str(tree2), "--seat", "agent1") == 0
            yield fd

    monkeypatch.setattr(board, "using_directory", spy_using)
    capsys.readouterr()
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 1
    assert "changed to" in capsys.readouterr().err
    assert tree1.is_dir() and tree2.is_dir()
    assert tickets(run)["T1"]["worktree"] == str(tree2.resolve())


def test_worktree_rm_does_not_clear_replacement_worktree_registered_during_removal(
    run, cleanup_tree, tmp_path, monkeypatch
):
    tree1 = cleanup_tree
    repo = tmp_path / "repo"
    tree2 = tmp_path / "wt2"
    git(repo, "worktree", "add", "-qb", "feature2", str(tree2))
    assert b(run, "done", "T1", "--seat", "user") == 0
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0

    real_git = board.git

    def spy_git(cwd, *args):
        if args[:2] == ("worktree", "remove"):
            assert b(run, "note", "T1", "new tree", "--worktree", str(tree2), "--seat", "orchestrator") == 0
        return real_git(cwd, *args)

    monkeypatch.setattr(board, "git", spy_git)
    assert b(run, "worktree-rm", "T1", "--seat", "agent1") == 0
    assert not tree1.exists()
    assert tree2.is_dir()
    assert tickets(run)["T1"]["worktree"] == str(tree2.resolve())


@pytest.mark.parametrize("order", [
    ["--seat", "agent1", "ran", "T1", "--"],
    ["ran", "T1", "--seat", "agent1", "--"],
    ["--seat", "agent1", "bg", "T1", "--"],
    ["bg", "T1", "--seat", "agent1", "--"],
    ["bg", "T1", "--", "CMD", "--seat", "agent1"],
    ["ran", "--bg", "T1", "--", "CMD", "--seat", "agent1"],
])
def test_ran_and_bg_strip_lane_trace_env_in_every_option_order(run, tmp_path, monkeypatch, order):
    wt = tmp_path / "wt"
    git(tmp_path, "init", "-q", str(wt))
    git(wt, "commit", "-q", "--allow-empty", "-m", "one")
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    for k in ("SE_WORKFLOW_ID", "SE_WORKFLOW_LANE", "SE_WORKFLOW_RUN", "SE_WORKFLOW_SEAT"):
        monkeypatch.setenv(k, f"val-{k}")
    out = tmp_path / "env.txt"
    cmd = (
        f'printf "%s|%s|%s|%s|%s|%s\\n"'
        f' "${{SE_WORKFLOW_ID-}}" "${{SE_WORKFLOW_LANE-}}" "${{SE_WORKFLOW_RUN-}}" "${{SE_WORKFLOW_SEAT-}}"'
        f' "${{TEAM_RUN-}}" "${{TEAM_SEAT-}}" > {out};'
        f' SE_WORKFLOW_LANE=custom sh -c \'printf "%s\\n" "$SE_WORKFLOW_LANE"\' >> {out}'
    )
    stub = tmp_path / "team_stub.py"
    stub.write_text("")
    real = subprocess.Popen

    def foreground(argv, **kw):
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        p = real(["bash", "-c", argv[2].replace(str(SCRIPTS / "team.py"), str(stub))], env=kw["env"])
        p.wait()
        return p

    if "bg" in order or "--bg" in order:
        monkeypatch.setattr(board.subprocess, "Popen", foreground)
    argv = [cmd if w == "CMD" else w for w in order]
    if "CMD" not in order:
        argv.append(cmd)
    assert b(run, *argv) == 0
    lines = out.read_text().splitlines()
    assert lines == [f"||||{run}|agent1", "custom"]
    assert os.environ["SE_WORKFLOW_LANE"] == "val-SE_WORKFLOW_LANE"


def test_clean_no_proxy_and_child_env_normalize_bracketed_ipv6(run, monkeypatch):
    assert board._clean_no_proxy("localhost,127.0.0.1,::1,[::1],lane-keys") == "localhost,127.0.0.1,::1,lane-keys"
    assert board._clean_no_proxy("[::1],::1,[fd7a::20],[::1]:8080,172.17.0.0/16") == "::1,fd7a::20,[::1]:8080,172.17.0.0/16"
    assert board._clean_no_proxy("localhost,127.0.0.1,172.17.0.0/16,lane-keys") == "localhost,127.0.0.1,172.17.0.0/16,lane-keys"
    assert board._clean_no_proxy("") == ""

    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    env_unset = board.child_env(run, "agent1")
    assert "NO_PROXY" not in env_unset and "no_proxy" not in env_unset

    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,::1,[::1],lane-keys,172.17.0.0/16")
    monkeypatch.setenv("no_proxy", "[::1],localhost,[fd7a::20],[::1]:8080,proxy.internal")
    env_set = board.child_env(run, "agent1")
    assert env_set["NO_PROXY"] == "localhost,127.0.0.1,::1,lane-keys,172.17.0.0/16"
    assert env_set["no_proxy"] == "::1,localhost,fd7a::20,[::1]:8080,proxy.internal"


@pytest.mark.parametrize("order", [
    ["--run", "R", "--seat", "agent1", "ran", "T1", "--", "CMD"],
    ["ran", "T1", "--run", "R", "--seat", "agent1", "--", "CMD"],
    ["ran", "T1", "--", "CMD", "--run", "R", "--seat", "agent1"],
    ["--run", "R", "--seat", "agent1", "bg", "T1", "--", "CMD"],
    ["bg", "T1", "--seat", "agent1", "--run", "R", "--", "CMD"],
    ["bg", "T1", "--", "CMD", "--seat", "agent1", "--run", "R"],
    ["ran", "--bg", "T1", "--", "CMD", "--seat", "agent1", "--run", "R"],
])
def test_ran_and_bg_normalize_no_proxy_ipv6_in_every_option_order(run, tmp_path, monkeypatch, order):
    wt = tmp_path / "wt"
    git(tmp_path, "init", "-q", str(wt))
    git(wt, "commit", "-q", "--allow-empty", "-m", "one")
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    raw_upper = "localhost,127.0.0.1,::1,[::1],lane-keys,172.17.0.0/16,custom.proxy"
    raw_lower = "[::1],localhost,127.0.0.1,::1,[fd7a::20],[::1]:8080,lane-keys"
    monkeypatch.setenv("NO_PROXY", raw_upper)
    monkeypatch.setenv("no_proxy", raw_lower)
    out = tmp_path / "proxy.txt"
    cmd = f'printf "%s\\n%s\\n" "${{NO_PROXY-}}" "${{no_proxy-}}" > {out}'
    stub = tmp_path / "team_stub.py"
    stub.write_text("")
    real = subprocess.Popen

    def foreground(argv, **kw):
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        p = real(["bash", "-c", argv[2].replace(str(SCRIPTS / "team.py"), str(stub))], env=kw["env"])
        p.wait()
        return p

    if "bg" in order or "--bg" in order:
        monkeypatch.setattr(board.subprocess, "Popen", foreground)
    argv = [str(run) if w == "R" else cmd if w == "CMD" else w for w in order]
    assert board.main(argv) == 0
    assert out.read_text().splitlines() == [
        "localhost,127.0.0.1,::1,lane-keys,172.17.0.0/16,custom.proxy",
        "::1,localhost,127.0.0.1,fd7a::20,[::1]:8080,lane-keys",
    ]
    assert os.environ["NO_PROXY"] == raw_upper
    assert os.environ["no_proxy"] == raw_lower


def test_bg_prints_pgid_and_warns_without_refusing_when_another_job_runs(run, tmp_path, monkeypatch, capsys):
    wt = tmp_path / "wt"
    wt.mkdir()
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    stub = tmp_path / "team_stub.py"
    stub.write_text("")
    real = subprocess.Popen
    pids = []

    def foreground(argv, **kw):
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        p = real(["bash", "-c", argv[2].replace(str(SCRIPTS / "team.py"), str(stub))], env=kw["env"])
        pids.append(p.pid)
        p.wait()
        return p

    monkeypatch.setattr(board.subprocess, "Popen", foreground)
    monkeypatch.setattr(board.holds, "running", lambda r, mine: False)
    capsys.readouterr()
    assert b(run, "bg", "T1", "--seat", "agent1", "--", "true") == 0
    got = capsys.readouterr()
    assert f"(pgid {pids[-1]})" in got.out
    assert "already running" not in got.err

    # another ticket running does not warn for T1
    monkeypatch.setattr(board.holds, "running", lambda r, mine: "T2" in mine)
    assert b(run, "bg", "T1", "--seat", "agent1", "--", "true") == 0
    got = capsys.readouterr()
    assert f"(pgid {pids[-1]})" in got.out and "already running" not in got.err

    # another job running on T1 warns to stderr without refusing
    monkeypatch.setattr(board.holds, "running", lambda r, mine: "T1" in mine)
    assert b(run, "--seat", "agent1", "bg", "T1", "--", "true") == 0
    got = capsys.readouterr()
    assert f"(pgid {pids[-1]})" in got.out
    assert "T1" in got.err and "already running" in got.err


@pytest.mark.parametrize(("seat", "want", "not_want"), [
    ("agent1", "First: `board put T1 --done` (or ask the orchestrator to run `board done T1`)", None),
    ("orchestrator", "First: `board done T1`", "board put T1 --done"),
])
def test_worktree_rm_no_pr_unfinished_names_put_done_for_workers_and_done_for_chiefs(
    run, no_pr_tree, seat, want, not_want, capsys
):
    assert b(run, "reopen", "T1", "not finished", "--seat", "orchestrator") == 0
    for argv in (("--seat", seat, "worktree-rm", "T1"), ("worktree-rm", "T1", "--seat", seat)):
        capsys.readouterr()
        assert b(run, *argv) == 1
        err = capsys.readouterr().err
        assert want in err
        if not_want:
            assert not_want not in err


@pytest.mark.parametrize("order", ORDERS)
def test_chief_note_empty_worktree_clears_missing_carried_worktree_and_refuses_live_or_worker(
    run, tmp_path, monkeypatch, capsys, order
):
    live = tmp_path / "live-wt"
    live.mkdir()
    b(run, "add", "one", "--worktree", str(live), "--seat", "user")
    carried(monkeypatch)

    # Worker seat is refused even when the path is gone.
    assert board.main(ORDERS[order]("note", ["T1", "--worktree", ""], ["--seat", "agent1"], ["--run", str(run)])) == 1
    assert "only the orchestrator or" in capsys.readouterr().err

    # Chief is refused while the recorded worktree still exists on disk.
    assert board.main(ORDERS[order]("note", ["T1", "--worktree", ""], ["--seat", "orchestrator"], ["--run", str(run)])) == 1
    assert "worktree still exists on disk; use board worktree-rm" in capsys.readouterr().err
    assert tickets(run)["T1"]["worktree"] == str(live.resolve())

    # Once the carried worktree is gone, take is refused with branch/clear instructions until chief clears it.
    live.rmdir()
    capsys.readouterr()
    assert b(run, "take", "T1", "--seat", "agent1") == 1
    err = capsys.readouterr().err
    assert """board note T1 "its branch" --branch BRANCH""" in err and 'board note T1 --worktree ""' in err

    assert board.main(ORDERS[order]("note", ["T1", "--worktree", ""], ["--seat", "orchestrator"], ["--run", str(run)])) == 0
    assert "cleared missing worktree" in capsys.readouterr().out
    assert tickets(run)["T1"]["worktree"] is None
    assert any(e.get("worktree_gone") for e in board.read_events(run)[0] if e["op"] == "note" and e["id"] == "T1")
    assert b(run, "take", "T1", "--seat", "agent1") == 0


def test_must_come_back_lists_both_when_spec_and_worktree_are_both_gone(run, tmp_path, monkeypatch, capsys):
    spec = tmp_path / "gone.md"
    board.change(run, lambda _: [board.event("user", "add", "T1", title="one", spec=str(spec), worktree=str(tmp_path / "gone-wt"))])
    carried(monkeypatch)
    capsys.readouterr()
    assert b(run, "take", "T1", "--seat", "agent1") == 1
    err = capsys.readouterr().err
    assert "board note T1 --spec PATH" in err
    assert """board note T1 "its branch" --branch BRANCH""" in err
    assert 'board note T1 --worktree ""' in err


@pytest.mark.parametrize("argv_for", [
    lambda r, s: ["--run", str(r), "handoff", "--seat", s],
    lambda r, s: ["--run", str(r), "--seat", s, "handoff"],
    lambda r, s: ["handoff", "--seat", s, "--run", str(r)],
    lambda r, s: ["--seat", s, "--run", str(r), "handoff"],
])
def test_handoff_seat_prints_numbered_mistakes_and_none_across_option_orders(run, capsys, argv_for):
    b(run, "add", "one", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    capsys.readouterr()
    assert board.main(argv_for(run, "agent1")) == 0
    out = capsys.readouterr().out
    assert "## Mistakes\n(none)" in out

    board.change(
        run,
        lambda _: [
            board.event("checker", "mistake", board.NO_TICKET, text="m1", for_seat="agent1", kind="untested-claim", what="Ran no tests.", quote="All tests pass.", fix="Run pytest."),
            board.event("checker", "mistake", board.NO_TICKET, text="m2", for_seat="agent1", kind="watched", what="Slept in shell.", quote="sleep 60", fix="Use board bg."),
            board.event("checker", "mistake", board.NO_TICKET, text="m3", for_seat="agent2", kind="off-ticket", what="Edited other file.", quote="edited x.py", fix="Stay on ticket."),
        ],
    )
    assert b(run, "answer", "1", "ran pytest", "--seat", "agent1") == 0
    assert b(run, "wrong", "2", "false alarm", "--seat", "orchestrator") == 0
    capsys.readouterr()
    assert board.main(argv_for(run, "agent1")) == 0
    out = capsys.readouterr().out
    mistakes_part = out.split("## Mistakes\n")[1]
    assert "- mistake 1, agent1 (untested-claim): Ran no tests. It answered: ran pytest" in mistakes_part
    assert "- mistake 2, agent1 (watched): Slept in shell. No answer. Struck: false alarm" in mistakes_part
    assert "mistake 3" not in mistakes_part and "agent2" not in mistakes_part

    # The orchestrator that only says who it is still gets the project's text.
    capsys.readouterr()
    assert b(run, "--seat", "orchestrator", "handoff") == 0
    assert "## What went wrong" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [
    ("--seat", "orchestrator", "reassign", "T2", "agent1", "it is free"),
    ("reassign", "T2", "agent1", "it is free", "--seat", "orchestrator"),
    ("reassign", "--seat", "orchestrator", "T2", "agent1", "it is free"),
])
def test_reassign_refusal_on_own_pr_records_no_hold_in_every_option_order(run, monkeypatch, capsys, argv):
    assert b(run, "add", "first", "--seat", "orchestrator") == 0
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent1") == 0
    assert b(run, "add", "second", "--seat", "orchestrator") == 0
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "1 open review thread" if t["pr"] == 7 else None)
    capsys.readouterr()
    assert b(run, *argv) == 1
    assert "PR 7 (T1) is agent1's and has 1 open review thread: finish it before another ticket" in capsys.readouterr().err
    assert [e for e in board.read_events(run)[0] if e["op"] == "hold"] == []
    assert tickets(run)["T2"]["state"] == "open"
    # Worker's own take still records the own-pr hold.
    assert b(run, "take", "T2", "--seat", "agent1") == 1
    assert [e["rule"] for e in board.read_events(run)[0] if e["op"] == "hold"] == ["own-pr"]


def test_show_single_ticket_prints_ran_sha_dirty_and_norun_across_option_orders(run, tmp_path, capsys):
    wt = tmp_path / "wt"
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    git = ["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    b(run, "add", "clean run", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "ran", "T1", "true", "--seat", "agent1") == 0

    for argv in (("show", "T1"), ("--seat", "orchestrator", "show", "T1"), ("show", "T1", "--seat", "orchestrator")):
        capsys.readouterr()
        assert b(run, *argv) == 0
        out = capsys.readouterr().out
        assert "  - ran " in out and f" agent1 on {head[:10]}: ran `true`: exit 0" in out
        assert "(dirty)" not in out

    # Dirty worktree run prints (dirty) beside the short commit SHA.
    (wt / "dirty.txt").write_text("x\n")
    assert b(run, "--seat", "agent1", "ran", "T1", "true") == 0
    capsys.readouterr()
    assert b(run, "show", "T1", "--seat", "orchestrator") == 0
    out = capsys.readouterr().out
    assert f" agent1 on {head[:10]} (dirty): ran `true`: exit 0" in out

    # board norun has no commit SHA and prints without "on <sha>", across --seat orders.
    b(run, "add", "docs only", "--seat", "user")
    for argv in (("--seat", "orchestrator", "norun", "T2", "docs only"), ("norun", "T2", "docs only", "--seat", "orchestrator")):
        assert b(run, *argv) == 0
        capsys.readouterr()
        assert b(run, "show", "T2") == 0
        out = capsys.readouterr().out
        assert "  - ran " in out and " orchestrator: nothing to run: docs only" in out
        assert " on " not in [ln for ln in out.splitlines() if ln.startswith("  - ran ")][0]


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("repo_first", [True, False])
def test_repo_option_on_add_note_and_put_across_all_option_orders(run, capsys, order, repo_first):
    # Invalid --repo exits 2 on add, note, and put.
    assert board.main(ORDERS[order]("add", ["bad", "--repo", "not-a-repo"], ["--seat", "orchestrator"], ["--run", str(run)])) == 2
    assert "is not OWNER/NAME" in capsys.readouterr().err

    # add with --repo before or after --pr and positional title.
    add_pos = ["--repo", "org/alpha", "--pr", "11", "first"] if repo_first else ["first", "--pr", "11", "--repo", "org/alpha"]
    assert board.main(ORDERS[order]("add", add_pos, ["--seat", "orchestrator"], ["--run", str(run)])) == 0
    assert tickets(run)["T1"]["repo"] == "org/alpha"

    # note with invalid --repo exits 2; non-chief cannot overwrite an existing repo; chief can via standalone --repo.
    assert board.main(ORDERS[order]("note", ["T1", "--repo", "bad"], ["--seat", "orchestrator"], ["--run", str(run)])) == 2
    assert board.main(ORDERS[order]("note", ["T1", "--repo", "org/beta"], ["--seat", "agent1"], ["--run", str(run)])) == 1
    assert tickets(run)["T1"]["repo"] == "org/alpha"
    note_pos = ["--repo", "org/beta", "T1"] if repo_first else ["T1", "--repo", "org/beta"]
    assert board.main(ORDERS[order]("note", note_pos, ["--seat", "orchestrator"], ["--run", str(run)])) == 0
    assert tickets(run)["T1"]["repo"] == "org/beta"

    # Non-chief can set --repo on a ticket that has none yet, via note or put, in every option order.
    assert b(run, "add", "second", "--seat", "orchestrator") == 0
    assert b(run, "take", "T2", "--seat", "agent1") == 0
    assert board.main(ORDERS[order]("put", ["T2", "--repo", "bad"], ["--seat", "agent1"], ["--run", str(run)])) == 2
    put_pos = ["--repo", "org/gamma", "--pr", "22", "T2"] if repo_first else ["T2", "--pr", "22", "--repo", "org/gamma"]
    assert board.main(ORDERS[order]("put", put_pos, ["--seat", "agent1"], ["--run", str(run)])) == 0
    assert (tickets(run)["T2"]["pr"], tickets(run)["T2"]["repo"]) == (22, "org/gamma")

    # print_taken includes recorded repo.
    assert b(run, "add", "third", "--repo", "org/delta", "--seat", "orchestrator") == 0
    capsys.readouterr()
    assert b(run, "take", "T3", "--seat", "agent4") == 0
    assert "  repo: org/delta" in capsys.readouterr().out


def test_repo_auto_captured_from_worktree_origin_and_survives_worktree_removal(run, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GH_REPO", raising=False)
    wt = tmp_path / "secondary-wt"
    git(tmp_path, "init", "-q", str(wt))
    git(wt, "commit", "-q", "--allow-empty", "-m", "init")
    git(wt, "remote", "add", "origin", "git@github.com:org/secondary.git")

    # Auto-infer repo from worktree origin when --pr is recorded without explicit --repo.
    assert b(run, "add", "sec work", "--worktree", str(wt), "--seat", "orchestrator") == 0
    assert tickets(run)["T1"]["repo"] is None
    assert b(run, "take", "T1", "--seat", "agent1") == 0
    assert b(run, "ran", "T1", "true", "--seat", "agent1") == 0
    assert b(run, "put", "T1", "--pr", "42", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["repo"] == "org/secondary"

    # Explicit --repo is preserved even when the worktree's origin points elsewhere.
    other_wt = tmp_path / "primary-wt"
    git(tmp_path, "init", "-q", str(other_wt))
    git(other_wt, "remote", "add", "origin", "https://github.com/org/primary.git")
    assert b(run, "add", "explicit wins", "--worktree", str(other_wt), "--repo", "org/override", "--seat", "orchestrator") == 0
    assert b(run, "take", "T2", "--seat", "agent4") == 0
    assert b(run, "put", "T2", "--pr", "99", "--seat", "agent4") == 0
    assert tickets(run)["T2"]["repo"] == "org/override"
    assert "org/override" in board.repos_of(tickets(run)["T2"])

    # Delete T1's worktree and clear it; pr_state, board left, pr_checked, repos_of, and outcome still resolve org/secondary.
    shutil.rmtree(wt)
    assert b(run, "note", "T1", "--worktree", "", "--seat", "orchestrator") == 0
    t1 = tickets(run)["T1"]
    assert t1["worktree"] is None and t1["repo"] == "org/secondary"
    assert board.repos_of(t1) == frozenset({"org/secondary"})

    seen_repos = []

    def fake_graphql(variables, cwd, repo, query=board.PR_QUERY):
        seen_repos.append((variables.get("number"), cwd, repo))
        if query == board.PR_NOW:
            return {"data": {"repository": {"pullRequest": {
                "state": "OPEN", "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN",
                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
            }}}}
        if query == board.THREADS:
            return {"data": {"repository": {"pullRequest": {
                "reviewThreads": {"nodes": [{"id": "PRRT_1", "isResolved": False}], "pageInfo": {"hasNextPage": False}},
            }}}}
        return {"data": {"repository": {"pullRequest": {
            "merged": True, "headRefOid": "deadbeef", "headRefName": "sec",
            "reviews": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}},
            "files": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}},
        }}}}

    monkeypatch.setattr(board, "gh_graphql", fake_graphql)
    assert board.pr_state(run, t1) == "OPEN"
    assert seen_repos[-1] == (42, None, "org/secondary")

    # pr_checked resolves open threads via t["repo"] without a worktree.
    monkeypatch.setattr(board, "pr_needs", PR_NEEDS)
    assert board.pr_checked(run, t1) == "1 open review thread"
    assert seen_repos[-1] == (42, None, "org/secondary")

    # board outcome resolves merged PR via stored repo without --repo or worktree, and records repo on outcome event.
    assert b(run, "outcome", "T1", "--seat", "orchestrator") == 0
    assert seen_repos[-1] == (42, None, "org/secondary")
    out_ev = [e for e in board.read_events(run)[0] if e["op"] == "outcome" and e["id"] == "T1"][-1]
    assert out_ev["repo"] == "org/secondary"

    # board left succeeds on a done ticket whose secondary-repo PR is CLOSED even after its worktree is gone.
    shutil.rmtree(other_wt)
    assert b(run, "note", "T2", "--worktree", "", "--seat", "orchestrator") == 0
    assert b(run, "done", "T1", "--seat", "orchestrator") == 0
    assert b(run, "norun", "T2", "closed unmerged", "--seat", "orchestrator") == 0
    assert b(run, "done", "T2", "--seat", "orchestrator") == 0
    monkeypatch.setattr(
        board,
        "gh_graphql",
        lambda variables, cwd, repo, query=board.PR_QUERY: {
            "data": {"repository": {"pullRequest": {"state": "CLOSED"}}}
        } if repo == "org/override" else pytest.fail(f"unexpected repo {repo}"),
    )
    capsys.readouterr()
    assert b(run, "left") == 0
    assert "nothing left" in capsys.readouterr().out


def test_a_forks_pr_repo_is_not_guessed_and_a_recorded_one_needs_no_option(run, tmp_path, monkeypatch):
    fork = tmp_path / "fork"
    git(tmp_path, "init", "-q", str(fork))
    git(fork, "remote", "add", "origin", "https://github.com/me/app.git")
    git(fork, "remote", "add", "upstream", "https://github.com/org/app.git")
    b(run, "add", "one", "--worktree", str(fork), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent1") == 0
    t = tickets(run)["T1"]
    assert t["repo"] is None and board.watched_ticket([t], 7, "org/app", str(tmp_path))["id"] == "T1"

    assert b(run, "note", "T1", "--repo", "org/app", "--seat", "agent1") == 0
    monkeypatch.setenv("GH_REPO", "org/other")
    read = []
    monkeypatch.setattr(board, "pr_facts", lambda pr, cwd, repo: read.append(repo) or {
        "merged": True, "rounds": 0, "lines": 1, "head": "a" * 40, "branch": "feature"})
    assert b(run, "backfill", "--seat", "orchestrator") == 0
    assert read == ["org/app"] and tickets(run)["T1"]["grade"]

    b(run, "add", "two", "--worktree", str(fork), "--seat", "user")
    b(run, "take", "T2", "--seat", "agent1")
    assert b(run, "put", "T2", "--pr", "8", "--repo", "org/typo", "--seat", "agent1") == 0
    t = tickets(run)["T2"]  # a wrong repo leaves the ticket under its own repo's checks
    assert board.ticket_of_pr({"T2": t}, 8, "org/app") is t and board.watched_ticket([t], 8, "org/app", "")["id"] == "T2"


def test_bg_bounds_pre_run_git_status_timeout_and_launches_command(run, tmp_path, monkeypatch, capsys):
    wt = tmp_path / "wt"
    git(tmp_path, "init", "-q", str(wt))
    git(wt, "commit", "-q", "--allow-empty", "-m", "one")
    sha = subprocess.run(["git", "-C", str(wt), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    real_git = shutil.which("git")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    slow_git = fake_bin / "git"
    # as git does: status locks the index to refresh it, unless told not to, and a kill leaves the lock
    slow_git.write_text(f"""#!/bin/sh
if [ "$1" = status ]; then [ "$GIT_OPTIONAL_LOCKS" = 0 ] || : > .git/index.lock; sleep 30; exit 0; fi
exec {shlex.quote(real_git)} "$@"
""")
    slow_git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(board, "GIT_STATUS_TIMEOUT", 0.2)

    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    sent = tmp_path / "sent.jsonl"
    stub = tmp_path / "team_stub.py"
    stub.write_text(f"import json, sys\nopen({str(sent)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    real = subprocess.Popen

    def foreground(argv, **kw):
        if not kw.get("start_new_session"):
            return real(argv, **kw)
        p = real(["bash", "-c", argv[2].replace(str(SCRIPTS / "team.py"), str(stub))], env=kw["env"])
        p.wait(timeout=5)
        return p

    monkeypatch.setattr(board.subprocess, "Popen", foreground)
    capsys.readouterr()
    t0 = time.monotonic()
    assert b(run, "--seat", "agent1", "bg", "T1", "--", "echo launched") == 0
    assert time.monotonic() - t0 < 3.0
    log = re.search(r"log (\S+\.log)", capsys.readouterr().out).group(1)
    assert Path(log).read_text().splitlines() == ["launched"]
    said = json.loads(sent.read_text().splitlines()[-1])[-1]
    assert said == f"T1: `echo launched` ended, exit 0, on {sha} (git status timed out) — log {log}"
    assert not (wt / ".git/index.lock").exists()  # it would refuse the seat's next commit


def test_a_git_status_that_times_out_leaves_no_lock(tmp_path, monkeypatch):
    slow_git = tmp_path / "git"
    slow_git.write_text('#!/bin/sh\n[ "$GIT_OPTIONAL_LOCKS" = 0 ] || : > index.lock\nexec sleep 30\n')
    slow_git.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    assert board.ask([str(slow_git), "status"], timeout=0.2) is None
    assert not (tmp_path / "index.lock").exists()


@pytest.mark.parametrize("order", [
    ["--seat", "agent1", "ran", "T1", "true"],
    ["ran", "--seat", "agent1", "T1", "true"],
    ["ran", "T1", "--seat", "agent1", "true"],
])
def test_ran_says_edits_were_not_checked_when_git_status_times_out(run, tmp_path, monkeypatch, capsys, order):
    wt = tmp_path / "wt"
    git(tmp_path, "init", "-q", str(wt))
    git(wt, "commit", "-q", "--allow-empty", "-m", "one")
    sha = subprocess.run(["git", "-C", str(wt), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    b(run, "add", "one", "--worktree", str(wt), "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")

    monkeypatch.setattr(board, "ask", lambda argv: f"{sha}\n" if "rev-parse" in argv else None)
    capsys.readouterr()
    assert b(run, *order) == 0
    assert f"scope: worktree at {sha}, uncommitted edits not checked: git status failed or took over 10 seconds" in capsys.readouterr().err
    t1 = tickets(run)["T1"]
    assert t1["ran"]["head"] == sha and board.run_problem(t1, sha, remote=True) is None  # a slow disk holds no merge

    # Fast clean status still records clean.
    monkeypatch.setattr(board, "ask", lambda argv: f"{sha}\n" if "rev-parse" in argv else "")
    capsys.readouterr()
    assert b(run, *order) == 0
    assert "clean worktree at " in capsys.readouterr().err
    t1 = tickets(run)["T1"]
    assert t1["ran"]["head"] == sha and not t1["ran"].get("dirty")
    assert board.run_problem(t1, sha, remote=True) is None


HOLD_ORDERS = [
    lambda r, s, to, why: ["--run", r, "--seat", s, "hold", to, why],
    lambda r, s, to, why: ["--seat", s, "--run", r, "hold", to, why],
    lambda r, s, to, why: ["hold", "--run", r, "--seat", s, to, why],
    lambda r, s, to, why: ["hold", to, "--seat", s, "--run", r, why],
    lambda r, s, to, why: ["hold", to, why, "--run", r, "--seat", s],
    lambda r, s, to, why: ["hold", to, why, "--seat", s, "--run", r],
]


@pytest.mark.parametrize("order", HOLD_ORDERS)
def test_hold_prints_blocked_actions_with_redaction_across_option_orders(run, capsys, order):
    secret = "sk-ant-api03-" + "A" * 40
    capsys.readouterr()
    assert board.main(order(str(run), "orchestrator", "agent1", f"stop {secret}")) == 0
    out = capsys.readouterr().out
    assert out == "agent1: held (stop [secret hidden]) — edits, commits and pushes are blocked until `board release agent1`\n"
    assert secret not in out + (run / "tickets.jsonl").read_text()

