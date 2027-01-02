"""master_board.py: the page with every lane's graded work, and the person's own grades given on it."""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import board
import master_board
import store
from test_board_server import post, prun, said, served  # noqa: F401  (prun and served are fixtures)

RUN = "2027-01-01-pages"
PIECE = {"lane": "pages", "run": RUN, "ticket": "T9", "attempt": "1"}


def piece(**changed):
    """One graded piece of work in a model's row, as sync/setup.sql sends it."""
    return {"lane": "pages", "run": RUN, "ticket": "T9", "agent": "s1", "attempt": 1, "effort": "high", "pr": 5, "points": 2,
            "grade": "C", "total": 2, "person": None, "work": "front end", "difficulty": "hard", "strengths": None, "weaknesses": None,
            "what_happened": "drew the <menu>", "deductions": [], "given_back": [], "graded_at": "2027-01-01T10:00:00+00:00",
            "parts": [{"part": "phone layout", "grade": "C", "points": 2, "why": "the table runs off"}]} | changed  # fmt: skip


def rated(points, at, ticket="T9", why="clean"):
    """What the Mac sends of a grade the person gave or took back at `at` o'clock."""
    return {"ticket": ticket, "points": points, "why": why, "said_at": f"2027-01-01T{at}:00:00+00:00"}


def counted(said, **changed):
    """A piece of work with a grade of the person's in its total."""
    return piece(**{"total": 3, "person": said, "rated": [said]} | changed)


def model(name, *results, average=2.0, work="front end"):
    types = [{"work": work, "means": "pages and their looks", "pieces": len(results), "average": average}]
    return {"model": name, "tickets": len(results), "average": average, "good_at": "pages, 2027-01-01: quick", "bad_at": None,
            "results": list(results), "metrics": {}, "work": types}  # fmt: skip


@pytest.fixture
def grades(monkeypatch):
    """What the Mac last sent this lane; a test puts its rows in."""
    rows = [model("m1", piece())]
    monkeypatch.setattr(store.FileStore, "master", lambda self: rows)
    return rows


def rate(url, grade, why="", origin="same", **of):
    return post(url, PIECE | {"grade": grade, "why": why} | of, origin, path="/rate")


def row(url, at="g-pages-2027-01-01-pages-T9-1") -> str:
    """The text of one piece of work on the page, without the letters its box offers."""
    page = urllib.request.urlopen(url + "/master", timeout=5).read().decode()
    got = re.search(rf'<details class="piece" id="{at}">(.*?)</details>', page, re.S)[1]
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<select.*?</select>", "", got, flags=re.S))).split())


def chosen(part: str) -> list[str]:
    return re.findall(r"<option selected>(\w)</option>", part)


def test_a_piece_shows_both_grades_the_total_and_the_reasons(served, grades):
    grades[:] = [model("m1", counted(rated(4, 11)))]
    text = row(served)
    assert "T9 PR 5 front end m1 high C 2 A 4 B 3" in text
    assert "phone layout C, the table runs off" in text and "drew the <menu>" in text and "the user A, clean" in text
    assert "not counted yet" not in text


def test_a_line_break_in_a_post_adds_no_header_to_the_answer(served, grades):
    _, headers, _ = rate(served, "A", "nice", ticket="T9\r\nX-Added: 1")
    assert "X-Added" not in headers and headers["Location"].endswith("-T9%0D%0AX-Added%3A%201-1")


def test_a_saved_grade_lands_on_its_piece_and_waits_until_it_is_counted(served, prun, grades):
    code, headers, _ = rate(served, "A", "looks great")
    assert (code, said(headers)) == (303, "saved: A for T9 in pages")
    assert headers["Location"].startswith("/master?") and headers["Location"].endswith("#g-pages-2027-01-01-pages-T9-1")
    assert "C 2 A 4 not counted yet C 2" in row(served) and "the user A, looks great" in row(served)
    (saved,) = store.store_for(prun).ratings()
    assert saved["value"] == {"lane": "pages", "run": RUN, "ticket": "T9", "attempt": 1, "points": 4, "why": "looks great"}
    grades[:] = [model("m1", counted({"ticket": "T9", "points": 4, "why": "looks great", "said_at": saved["ts"]}))]
    assert "C 2 A 4 B 3" in row(served) and "not counted yet" not in row(served)


def test_a_grade_of_the_whole_run_stands_on_each_piece_and_in_its_own_box(served, grades):
    grades[:] = [model("m1", piece(), piece(ticket="T8", pr=None)), model("m2", piece(run="2026-12-30-pages"))]
    _, headers, _ = rate(served, "B", "did as asked", ticket="", attempt="0")
    assert said(headers) == "saved: B for the whole run in pages"
    page = urllib.request.urlopen(served + "/master", timeout=5).read().decode()
    assert page.count("not counted yet") == 2  # the other run's piece has none
    of_run = page.split('id="g-pages-2027-01-01-pages"')[1].split('<div class="heads">')[0]
    assert chosen(of_run) == ["B"] and 'value="did as asked"' in of_run
    assert chosen(page.split('id="g-pages-2027-01-01-pages-T9-1"')[1].split("</details>")[0]) == []
    rate(served, "", ticket="", attempt="0")  # taken back
    assert "not counted yet" not in urllib.request.urlopen(served + "/master", timeout=5).read().decode()


@pytest.mark.parametrize("ticket, attempt", [("T9", "1"), ("", "0")])
def test_a_counted_grade_taken_back_is_gone_at_once(served, grades, ticket, attempt):
    grades[:] = [model("m1", counted(rated(4, 11, ticket)))]
    rate(served, "", ticket=ticket, attempt=attempt)
    assert "C 2 - not counted yet B 3" in row(served) and "the user" not in row(served)
    page = urllib.request.urlopen(served + "/master", timeout=5).read().decode()
    assert chosen(page) == [] and 'value="clean"' not in page
    rate(served, "D", ticket="T9")
    assert "C 2 D 1 not counted yet B 3" in row(served)


def test_a_grade_given_here_and_taken_back_on_another_lanes_board_stays_gone(served, prun, grades):
    rate(served, "A", "looks great")
    later = {**rated(None, 11, why=""), "said_at": "2999-01-01T00:00:00+00:00"}
    grades[:] = [model("m1", piece(rated=[later]))]
    assert "C 2 - C 2" in row(served) and "not counted yet" not in row(served) and "looks great" not in row(served)
    assert chosen(urllib.request.urlopen(served + "/master", timeout=5).read().decode()) == []


def test_a_piece_whose_own_grade_was_taken_back_has_the_one_of_its_run(served, grades):
    of_run, own = rated(3, 10, ticket="", why="did as asked"), rated(4, 11)
    grades[:] = [model("m1", counted(own, rated=[of_run, own]))]
    rate(served, "")
    assert "C 2 B 3 not counted yet B 3" in row(served) and "the user B, did as asked" in row(served)


def test_a_plan_says_what_it_counts_as_with_the_grade_of_its_run(served, grades):
    plan = {"grade": "C", "points": 2, "why": "missed the phone", "work": "planning"}
    grades[:] = [model("m1", counted(rated(4, 11, ticket=""), plan=plan | {"total": 3}), piece(ticket="T8", plan=plan | {"total": 2}))]
    assert "its plan C, missed the phone; with the user's grade of the run this counts as 3" in row(served)
    assert "missed the phone what" in row(served, "g-pages-2027-01-01-pages-T8-1")


def test_a_grade_of_one_piece_is_not_one_of_the_same_ticket_in_another_run(served, grades):
    grades[:] = [model("m1", piece(), piece(run="2027-01-05-pages"))]
    rate(served, "A", "looks great")
    assert "A 4 not counted yet" in row(served) and "not counted yet" not in row(served, "g-pages-2027-01-05-pages-T9-1")


@pytest.mark.parametrize("given, why", [({"grade": "E"}, "one of A, B, C, D, F"), ({"grade": "A", "lane": ""}, "names a lane"),
                                        ({"grade": "A", "attempt": "x"}, "names a lane")])  # fmt: skip
def test_what_is_no_grade_is_refused_with_the_reason(served, grades, given, why):
    _, headers, _ = rate(served, **given)
    assert said(headers).startswith("not saved: ") and why in said(headers)
    assert "not counted yet" not in row(served)


def test_a_grade_from_another_site_is_refused(served, grades):
    assert rate(served, "A", origin="http://evil.example")[0] == 403
    assert "not counted yet" not in row(served)


def test_models_are_compared_by_type_and_the_best_of_several_is_marked(prun, grades):
    grades[:] = [model("m1", piece(), average=2.0), model("m2", piece(ticket="T8"), average=3.5), model("m3", piece(ticket="T7"), work="docs")]
    table = master_board.compare(grades)
    line = next(r for r in table.split("<tr>") if "<b>front end</b>" in r)
    assert "pages and their looks" in line and re.findall(r'class="n best">(\w [\d.]+)', line) == ["A 3.5"]
    assert "best" not in next(r for r in table.split("<tr>") if "<b>docs</b>" in r)  # nobody to compare it with


def test_grades_of_a_mac_from_before_this_still_show(served, grades):
    old = {k: v for k, v in piece().items() if k not in ("run", "total", "person")}
    grades[:] = [model("m1", old)]
    assert "C 2 - C 2" in row(served, "g-pages--T9-1")


def test_a_board_with_no_grades_yet_says_when_they_come(served, grades):
    grades.clear()
    assert "No grades from other lanes yet" in urllib.request.urlopen(served + "/master", timeout=5).read().decode()


def test_only_a_served_board_has_the_button(served, prun):
    assert "Show master board</a>" in urllib.request.urlopen(served, timeout=5).read().decode()
    events = board.read_events(prun)[0]
    assert "Show master board</a>" not in board.views(prun, events, server=False)[1]


def test_a_lanes_board_has_a_button_to_the_live_view_of_its_browsers(served, prun):
    page = lambda: urllib.request.urlopen(served, timeout=5).read().decode()  # noqa: E731
    assert "Show live view" not in page()  # a team on your own machine has none
    lineup = prun / "lineup.json"
    had = json.loads(lineup.read_text()) if lineup.exists() else {}
    lineup.write_text(json.dumps(had | {"live_view": "http://127.0.0.1:16592/"}))
    assert '<a class="show" href="http://127.0.0.1:16592/" target="_blank" rel="noopener">Show live view</a>' in page()


def test_board_models_gives_the_persons_grade_too(prun, grades, capsys):
    plan = {"grade": "C", "points": 2, "why": "missed the phone", "work": "planning", "total": 3}
    grades[:] = [model("m1", counted(rated(4, 11, ticket=""), plan=plan))]
    grades[0]["metrics"] = dict.fromkeys(("fix_rounds", "regressions", "mistakes", "median_minutes"), 0)
    assert board.main(["--run", str(prun), "models", "m1"]) == 0
    said = capsys.readouterr().out
    assert "the user's own grade: A, clean; with it this counts as 3" in said
    assert "its plan: C, missed the phone; with the user's grade of the run this counts as 3" in said
