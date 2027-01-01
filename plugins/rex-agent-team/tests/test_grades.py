"""The grades table: what `board grade` saves for each ticket and agent."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import board
import pg
import store
from test_board_rules import ROSTER, b, card, run, tickets  # noqa: F401  (run is a fixture)
from test_loop import ORCH, merged, pr, started  # noqa: F401  (pr is a fixture)

WORDS = ("--work", "database and UI", "--difficulty", "hard, live table",
         "--strengths", "careful with locks", "--weaknesses", "skips empty lists")  # fmt: skip


@pytest.fixture(params=["files", "a team's"])
def team(request, monkeypatch):
    """A run on each kind of record."""
    if request.param == "files":
        return request.getfixturevalue("run")
    monkeypatch.setenv("BOARD_LIVE", "0")
    monkeypatch.setenv("GH_REPO", "owner/repo")
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    return request.getfixturevalue("fake_pg")("r1", ROSTER)


@pytest.fixture
def clock(monkeypatch):
    """Each event a minute after the one before it."""
    n = iter(range(10, 60))
    monkeypatch.setattr(board, "now", lambda: f"2026-12-30T10:{next(n)}:00+00:00")


def saved(run, tid="T1"):
    return store.store_for(run).grades(tid)


def test_a_merged_pr_saves_its_points_and_why_then_the_words(team, pr, capsys):
    started(team, pr=7)
    b(team, "round", "T1", "fix", "missed the empty list case", *ORCH)
    b(team, "round", "T1", "rebase", "main moved", *ORCH)
    merged(team, pr, rounds=3)
    (first,) = saved(team)
    assert (first["agent"], first["pr"], first["points"], first["grade"]) == ("agent2", 7, 3, "B")
    assert first["deductions"] == [{"points": -1, "why": "missed the empty list case"}]
    assert (first["what_happened"], first["fix_rounds"], first["regressions"]) == (None, 1, 0)

    b(team, "grade", "T1", "told twice to reuse the table", "--deduct", "no-context", *ORCH)
    capsys.readouterr()
    assert b(team, "grade", "T1", "x" * 500, *WORDS, *ORCH) == 0  # a grade's words have no length limit
    assert "agent2 has a C (2 points)" in capsys.readouterr().out
    (e,) = saved(team)
    assert (e["points"], e["grade"], e["work"], e["difficulty"]) == (2, "C", "database and UI", "hard, live table")
    assert (e["strengths"], e["weaknesses"], e["what_happened"]) == ("careful with locks", "skips empty lists", "x" * 500)
    assert e["deductions"][1] == {"points": -1, "why": "told twice to reuse the table"}


def test_a_ticket_with_no_pr_is_graded_and_counts_on_the_card(team):
    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    assert saved(team) == []  # nothing to say of it yet
    b(team, "grade", "T1", "found the login bug", "--work", "QA", *ORCH)
    (e,) = saved(team)
    assert (e["pr"], e["points"], e["grade"], e["work"], e["difficulty"]) == (None, 4, "A", "QA", None)
    assert card(team, "agent2")["items"] == [{"id": "T1", "grade": "A", "reason": "graded"}]


@pytest.mark.parametrize("waits", [(), ("--human",)], ids=["blocked", "waiting on the user"])
def test_work_on_a_ticket_left_blocked_is_graded_and_named_until_it_is(team, capsys, waits):
    """A QA seat that could not finish leaves its ticket blocked, never done: its work still counts."""
    started(team)
    b(team, "put", "T1", "--seat", "agent2")
    b(team, "block", "T1", "checkout needs a test card", *waits, *ORCH)
    b(team, "add", "a question no seat worked on", *ORCH)
    b(team, "block", "T2", "which colour?", *waits, *ORCH)
    capsys.readouterr()
    b(team, "cards")
    assert "Not graded yet: T1 (" in capsys.readouterr().out
    assert b(team, "grade", "T1", "checked 9 of 10 pages and found a dead link", *WORDS, *ORCH) == 0
    (e,) = saved(team)
    assert (e["agent"], e["points"], e["what_happened"]) == ("agent2", 4, "checked 9 of 10 pages and found a dead link")
    capsys.readouterr()
    b(team, "cards")
    assert "Not graded yet" not in capsys.readouterr().out
    assert b(team, "grade", "T2", "nobody did it", *WORDS, *ORCH) == 1
    assert "no seat put it back" in capsys.readouterr().err


def test_a_plain_note_is_no_grade(team):
    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    assert b(team, "grade", "T1", "two heads needed a rebase", *ORCH) == 0
    assert saved(team) == [] and card(team, "agent2")["items"] == []


def test_points_come_back_with_a_reason_and_never_past_an_a(team, pr):
    started(team, pr=7)
    for n in range(5):
        b(team, "round", "T1", "fix", f"nitpick {n}", *ORCH)
    merged(team, pr, rounds=6)
    assert saved(team)[0]["points"] == 0
    assert b(team, "grade", "T1", "the rounds were only nitpicks", "--give-back", "3", *ORCH) == 0
    (e,) = saved(team)
    assert (e["points"], e["grade"]) == (3, "B")
    assert e["given_back"] == [{"points": 3, "why": "the rounds were only nitpicks"}]
    assert card(team, "agent2")["grade"] == "B"
    assert b(team, "grade", "T1", "getting better every ticket", "--give-back", "4", *ORCH) == 0
    assert saved(team)[0]["points"] == 4
    assert b(team, "grade", "T1", "x", "--give-back", "0", *ORCH) == 2
    assert b(team, "grade", "T1", "I earned it", "--give-back", "1", "--seat", "agent2") == 1  # only a chief
    assert "nitpicks" not in board.pick_up_here(team).split("## What went wrong")[1].split("##")[0]


def test_points_come_off_in_the_orchestrators_own_words(team):
    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    assert b(team, "grade", "T1", "left the server running", "--deduct", "1.5", *ORCH) == 0
    (e,) = saved(team)
    assert (e["points"], e["deductions"]) == (2.5, [{"points": -1.5, "why": "left the server running"}])
    assert b(team, "grade", "T1", "x", "--deduct", "9", *ORCH) == 2


def test_a_second_grade_keeps_the_first_marked_replaced(team):
    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "looked fine", *WORDS, *ORCH)
    b(team, "grade", "T1", "it missed a page", "--weaknesses", "stops early", *ORCH)
    old, new = saved(team)
    assert (old["what_happened"], old["replaced"]) == ("looked fine", True)
    assert (new["what_happened"], new["weaknesses"], "replaced" in new) == ("it missed a page", "stops early", False)


def test_a_regression_found_later_corrects_the_saved_grade(team, pr):
    started(team, pr=7)
    merged(team, pr, rounds=1)
    b(team, "done", "T1", *ORCH)
    b(team, "grade", "T1", "clean", *WORDS, *ORCH)
    assert saved(team)[0]["grade"] == "A"
    b(team, "regression", "T1", "logins fail on Safari", *ORCH)
    (e,) = saved(team)
    assert (e["grade"], e["regressions"], e["what_happened"]) == ("C", 1, "clean")
    assert e["deductions"] == [{"points": -2, "why": "logins fail on Safari"}]


def test_a_follow_up_ticket_costs_the_saved_grade_of_the_first(team, pr):
    started(team, pr=7)
    merged(team, pr, rounds=1)
    b(team, "add", "the rest", "--followup-of", "T1", *ORCH)
    assert saved(team)[0]["deductions"] == [{"points": -1, "why": "needed 1 follow-up ticket"}]


def test_the_agent_that_lost_the_ticket_has_an_entry_of_its_own(team, pr):
    started(team)
    b(team, "reassign", "T1", "agent1", "stuck for two hours", *ORCH)
    b(team, "put", "T1", "--pr", "7", "--seat", "agent1")
    merged(team, pr, rounds=1)
    b(team, "grade", "T1", "quick", *WORDS, *ORCH)
    got = {e["agent"]: e for e in saved(team)}
    assert (got["agent2"]["grade"], got["agent1"]["grade"]) == ("F", "A")
    assert got["agent2"]["deductions"] == [{"points": -4, "why": "reassigned to agent1: stuck for two hours"}]
    assert (got["agent2"]["what_happened"], got["agent1"]["what_happened"]) == (None, "quick")


def test_the_difficulty_given_with_the_ticket_is_the_grades(team):
    b(team, "add", "work", "--class", "build", "--difficulty", "easy, one page", *ORCH)
    b(team, "take", "T1", "--seat", "agent2")
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "fine", "--work", "UI", *ORCH)
    assert saved(team)[0]["difficulty"] == "easy, one page"


def test_the_same_agents_next_try_is_graded_apart(team, capsys):
    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "every page checked", *WORDS, *ORCH)
    b(team, "reopen", "T1", "it never opened the login page", "--defect", *ORCH)
    b(team, "take", "T1", "--seat", "agent2")
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "checked it with a new account", *WORDS, *ORCH)
    assert "agent2 has an A (4 points)" in capsys.readouterr().out.splitlines()[-1]
    assert [(e["attempt"], e["grade"], e["what_happened"], "replaced" in e) for e in saved(team)] == [
        (1, "F", "every page checked", False), (2, "A", "checked it with a new account", False)]
    assert [i["grade"] for i in card(team, "agent2")["items"]] == ["F", "A"]


def test_a_grade_goes_to_the_agents_newest_try(team, pr):
    started(team, pr=7)
    merged(team, pr, rounds=1)
    b(team, "reopen", "T1", "one more page to do", *ORCH)
    b(team, "take", "T1", "--seat", "agent2")
    b(team, "reassign", "T1", "agent1", "went silent", *ORCH)
    b(team, "put", "T1", "--pr", "8", "--seat", "agent1")
    b(team, "grade", "T1", "stopped halfway", *WORDS, "--for", "agent2", *ORCH)
    assert [(e["attempt"], e["pr"], e["grade"], e["what_happened"]) for e in saved(team) if e["agent"] == "agent2"] == [
        (1, 7, "A", None), (2, None, "F", "stopped halfway")]


def test_losing_a_graded_ticket_corrects_its_saved_grade(team):
    started(team, pr=7)
    b(team, "grade", "T1", "good so far", *WORDS, *ORCH)
    assert saved(team)[0]["grade"] == "A"
    b(team, "reassign", "T1", "agent1", "never answered the review", *ORCH)
    (e,) = saved(team)
    assert (e["agent"], e["grade"], e["what_happened"]) == ("agent2", "F", "good so far")


def test_a_struck_mistake_leaves_the_saved_grade(team):
    started(team)
    board.change(team, lambda _: [board.event("checker", "mistake", board.NO_TICKET, for_seat="agent2", text="wrong fact",
                                              kind="wrong-fact", what="x", quote="x", fix="read it")])  # fmt: skip
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "fine", *WORDS, *ORCH)
    assert saved(team)[0]["mistakes"] == 1
    assert b(team, "wrong", "1", "the fact was right", *ORCH) == 0
    assert saved(team)[0]["mistakes"] == 0


def test_the_effort_is_the_one_the_work_was_done_at(team):
    def at(effort):
        roster = json.loads(json.dumps(ROSTER))
        roster["agents"]["agent2"]["reasoning"] = effort
        if store.store_for(team).run_id:
            store.store_for(team).write_roster(roster)
        else:
            (team / "agents.json").write_text(json.dumps(roster))

    at("low")
    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    at("high")  # restarted since
    b(team, "grade", "T1", "fine", *WORDS, *ORCH)
    assert saved(team)[0]["effort"] == "low"


def test_an_effort_in_the_models_name_is_told_apart(run):
    roster = json.loads((run / "agents.json").read_text())
    roster["agents"]["agent2"] |= {"model": "gemini-4-neon-high", "reasoning": "high"}
    (run / "agents.json").write_text(json.dumps(roster))
    started(run)
    b(run, "put", "T1", "--done", "--seat", "agent2")
    b(run, "grade", "T1", "fine", *WORDS, *ORCH)
    assert (saved(run)[0]["model"], saved(run)[0]["effort"]) == ("gemini-4-neon", "high")


def test_each_try_has_its_own_minutes_and_mistakes(team, clock):
    def called_out():
        board.change(team, lambda _: [board.event("checker", "mistake", board.NO_TICKET, for_seat="agent2", text="wrong fact",
                                                  kind="wrong-fact", what="x", quote="x", fix="read it")])  # fmt: skip

    started(team)
    called_out()
    called_out()
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "missed a page", *WORDS, *ORCH)
    b(team, "reopen", "T1", "one page is missing", "--defect", *ORCH)
    b(team, "take", "T1", "--seat", "agent2")
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "all there now", *WORDS, *ORCH)
    assert [(e["grade"], e["minutes"], e["mistakes"]) for e in saved(team)] == [("F", 3, 2), ("A", 1, 0)]


def test_a_follow_up_moved_to_another_ticket_gives_the_first_its_point_back(team, pr):
    for n in (1, 2):
        started(team, n=n, pr=n)
        merged(team, pr, rounds=1, tid=f"T{n}")
    b(team, "add", "the rest", "--followup-of", "T1", *ORCH)
    b(team, "take", "T3", "--seat", "agent2")
    b(team, "put", "T3", "--pr", "3", "--seat", "agent2")
    assert (saved(team)[0]["points"], saved(team, "T2")[0]["points"]) == (3, 4)
    assert b(team, "outcome", "T3", "--followup-of", "T2", *ORCH) == 0
    assert (saved(team)[0]["points"], saved(team, "T2")[0]["points"]) == (4, 3)


def test_mistakes_count_on_the_ticket_the_agent_was_on(run):
    def called_out(n):
        text = f"mistake {n}"
        board.change(run, lambda _: [board.event("checker", "mistake", board.NO_TICKET, for_seat="agent2", text=text,
                                                 kind="wrong-fact", what=text, quote=text, fix="read it")])  # fmt: skip

    started(run)
    called_out(1)
    called_out(2)
    b(run, "put", "T1", "--done", "--seat", "agent2")
    started(run, n=2)
    called_out(3)
    b(run, "grade", "T1", "fine", *WORDS, *ORCH)
    assert saved(run)[0]["mistakes"] == 2


def test_a_grade_the_table_did_not_take_stays_on_the_board(team, monkeypatch, capsys):
    def down(self, *_):
        raise pg.PgError("relation \"grades\" does not exist")

    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    monkeypatch.setattr(type(store.store_for(team)), "save_grades", down)
    assert b(team, "grade", "T1", "fine", *WORDS, *ORCH) == 0
    assert "do not repeat the command" in capsys.readouterr().err
    assert [e["what_happened"] for e in board.read_events(team)[0] if e["op"] == "grade"] == ["fine"]


def test_cards_name_the_finished_tickets_nobody_graded(team, capsys):
    for n in (1, 2):
        started(team, n=n)
        b(team, "put", f"T{n}", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "fine", *WORDS, *ORCH)
    capsys.readouterr()
    b(team, "cards")
    assert "Not graded yet: T2" in capsys.readouterr().out
    b(team, "reopen", "T1", "one more page to do", *ORCH)
    b(team, "take", "T1", "--seat", "agent2")
    b(team, "put", "T1", "--done", "--seat", "agent2")
    capsys.readouterr()
    b(team, "cards")
    assert "Not graded yet: T1, T2" in capsys.readouterr().out


def test_a_run_with_no_lanes_grades_says_so(team, capsys):
    assert b(team, "models") == 0
    assert "No grades from other lanes yet" in capsys.readouterr().out


def test_a_regression_of_work_with_no_pr_costs_its_seat_two_points(team, capsys):
    started(team)
    assert b(team, "regression", "T1", "search is down", *ORCH) == 1  # still being worked on
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "grade", "T1", "switched search on", *WORDS, *ORCH)
    assert b(team, "regression", "T1", "search took the site down", *ORCH) == 0
    (e,) = saved(team)
    assert (e["agent"], e["grade"], e["regressions"], e["what_happened"]) == ("agent2", "C", 1, "switched search on")
    assert e["deductions"] == [{"points": -2, "why": "search took the site down"}]
    assert (card(team, "agent2")["grade"], card(team, "agent2")["regressions"]) == ("C", 1)
    assert tickets(team)["T2"]["title"].startswith("Audit T1")
    assert board.pick_up_here(team).count("search took the site down") == 2  # the audit's title, and once as what went wrong


def test_a_regression_of_a_done_ticket_waits_for_its_open_pr_to_merge(team, capsys):
    started(team, pr=7)
    b(team, "norun", "T1", "a comment", *ORCH)
    assert b(team, "done", "T1", *ORCH) == 0
    assert b(team, "regression", "T1", "search is down", *ORCH) == 1
    assert "T1 has no merged outcome" in capsys.readouterr().err


@pytest.mark.parametrize("left", [[], ["put", "T1", "--pr", "7"], ["drop", "T1", "stuck"]],
                         ids=["held", "in review", "dropped"])  # fmt: skip
def test_a_move_says_whose_f_it_is_and_how_to_give_it_back(team, capsys, left):
    started(team)
    if left:
        b(team, *left, "--seat", "agent2")
    capsys.readouterr()
    assert b(team, "reassign", "T1", "agent1", "the user moved agent2 to other work", *ORCH) == 0
    said = capsys.readouterr().out
    assert 'board grade T1 "<why>" --for agent2 --give-back 4' in said
    b(team, "grade", "T1", "the user moved it", "--for", "agent2", "--give-back", "4", *ORCH)
    assert card(team, "agent2")["grade"] == "A"


def test_a_move_that_costs_nobody_says_so_of_nobody(team, capsys):
    started(team)
    b(team, "put", "T1", "--done", "--seat", "agent2")
    b(team, "reopen", "T1", "the user wants more", *ORCH)
    capsys.readouterr()
    assert b(team, "reassign", "T1", "agent1", "agent2 is on other work", *ORCH) == 0
    assert "has an F" not in capsys.readouterr().out
    assert card(team, "agent2")["items"] == []


def master(**changed):
    """One model's row of the shared table, as sync/setup.sql builds it."""
    return {"model": "m1", "tickets": 5, "average": 3.4, "good_at": "x, 2026-12-31: fast\ny, 2026-12-30: careful",
            "bad_at": None, "results": [], "metrics": {"fix_rounds": 2, "regressions": 0, "mistakes": 7, "median_minutes": 9,
            "prs": 2, "pr_average": 2.0, "others": 3, "other_average": 4.0} | changed}  # fmt: skip


def test_models_shows_pr_work_apart_and_what_every_run_said(run, monkeypatch, capsys):
    monkeypatch.setattr(store.FileStore, "master", lambda self: [master()])
    assert b(run, "models") == 0
    said = capsys.readouterr().out
    assert "its work on PRs: C (2.0) over 2" in said
    assert "with no PR: A (4.0) over 3" in said
    assert "good at: x, 2026-12-31: fast" in said and "careful" not in said and "and 1 earlier: board models m1" in said
    for name in ("m1", "m1-high"):  # a roster's name for a model can end in its effort
        assert b(run, "models", name) == 0
        assert "y, 2026-12-30: careful" in capsys.readouterr().out


def test_models_reads_a_row_from_before_the_averages_were_apart(run, monkeypatch, capsys):
    old = master()
    old["metrics"] = {k: old["metrics"][k] for k in ("fix_rounds", "regressions", "mistakes", "median_minutes")}
    monkeypatch.setattr(store.FileStore, "master", lambda self: [old])
    assert b(run, "models") == 0
    assert "its " not in capsys.readouterr().out
