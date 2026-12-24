"""epic.py over a small spec folder: lane order, references, check, questions and status (fake gh)."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import epic

BODY = """
# PR {pr}: {title}

## Why
Because.

## Read first
- a doc

## Files to change
- `a.py`

## Not verified, for the lane to settle first
- How long the pass takes.
- **Settled 2026-11-16, read in code:** it holds a lock.

## For the user
1. Keep the row? I recommend no, because it is never read.
2. Which page shows it?

## Acceptance
- [ ] it works

## Out of scope
- the rest
"""


def spec(
    folder: Path,
    pr: str,
    tier: str,
    needs="[]",
    unblocks="[]",
    status="spec",
    body=None,
):
    text = (
        f"---\npr: {pr}\ntier: {tier}\nneeds: {needs}\nunblocks: {unblocks}\n"
        f"branch: eq/{pr}\nstatus: {status}\n---\n"
    ) + (body if body is not None else BODY.format(pr=pr, title=f"spec {pr}"))
    (folder / f"{pr}-slug.md").write_text(text)


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "epic"
    f.mkdir()
    (f / "00-README.md").write_text("# not a spec\n")
    spec(f, "01", "0", unblocks="[02]")
    spec(f, "02", "1", needs="[01]")
    spec(f, "10", "1", needs="[02]")
    spec(f, "04a", "2", needs="[02]")
    spec(f, "04b", "2", needs="[04a]")
    spec(f, "05", "3", needs="[04, Tier 1, '#2005']")
    spec(f, "40", "none", status="held")
    return f


def test_list_orders_by_tier_then_pr_and_skips_the_readme(folder, capsys):
    assert epic.main(["list", str(folder), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["pr"] for r in rows] == ["01", "02", "10", "04a", "04b", "05", "40"]


def test_references_resolve_to_a_pr_a_family_a_tier_or_an_outside_pr(folder):
    specs = epic.load(folder)
    assert epic.resolve("04a", specs) == ["04a"]
    assert epic.resolve("04", specs) == ["04a", "04b"]
    assert epic.resolve("Tier 1", specs) == ["02", "10"]
    assert epic.resolve("#2005", specs) == []
    assert epic.resolve("99", specs) is None
    assert epic.resolve("Tier 9", specs) is None


def test_an_answer_marker_counts_only_at_the_start_of_an_item():
    assert epic.ANSWERED.search("Settled 2026-11-16: the Runs page.")
    assert epic.ANSWERED.search(
        "**Settled 2026-11-16, read in code:** it holds a lock."
    )
    assert not epic.ANSWERED.search("Wait until pricing is settled? I recommend yes.")


def test_a_yaml_block_list_is_read(tmp_path):
    p = tmp_path / "07-x.md"
    p.write_text(
        "---\npr: '07'\nneeds:\n  - 04a\n  - '#2005'\nstatus: spec\n---\n# PR 07: x\n"
    )
    assert epic.parse_spec(p).needs == ["04a", "#2005"]


def test_check_passes_a_sound_folder(folder, capsys):
    assert epic.main(["check", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "0 errors" in out
    assert (
        "has no recommendation: Which page shows it?" in out
    )  # a warning, not an error


def test_check_reports_unknown_refs_cycles_missing_keys_and_sections(folder, capsys):
    spec(
        folder, "01", "0", needs="[04b]", unblocks="[99]"
    )  # 01 -> 04b -> 04a -> 02 -> 01
    (folder / "06-bad.md").write_text("---\npr: 06\ntier: 3\n---\n# PR 06\n## Why\nx\n")
    assert epic.main(["check", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "unblocks '99' names no spec" in out
    assert "needs cycle: " in out and "01" in out.split("needs cycle: ")[1]
    assert "06-bad.md: frontmatter lacks needs, unblocks, branch, status" in out
    assert "06-bad.md: no '## Acceptance' section" in out


def test_an_unclosed_frontmatter_is_bad_input(folder, capsys):
    (folder / "07-open.md").write_text("---\npr: 07\n")
    assert epic.main(["check", str(folder)]) == 2
    assert "not closed" in capsys.readouterr().err


def test_questions_lists_open_items_and_counts_points(folder, capsys):
    body = BODY.format(pr="02", title="two").replace(
        "2. Which page shows it?", "2. Settled 2026-11-16: the Runs page."
    )
    spec(folder, "02", "1", needs="[01]", body=body)
    assert epic.main(["questions", str(folder), "--json"]) == 0
    rows = {r["pr"]: r for r in json.loads(capsys.readouterr().out)}
    assert [q["text"] for q in rows["02"]["for_human"]] == [
        "Keep the row? I recommend no, because it is never read."
    ]
    assert rows["01"]["for_human"][1] == {
        "text": "Which page shows it?",
        "recommendation": False,
    }
    assert (rows["01"]["not_verified_open"], rows["01"]["not_verified_settled"]) == (
        1,
        1,
    )
    assert epic.main(["questions", str(folder), "--spec", "02"]) == 0
    out = capsys.readouterr().out
    assert "02.1 Keep the row?" in out and "1 questions for the user in 1 specs" in out
    assert epic.main(["questions", str(folder), "--spec", "77"]) == 2


def test_the_questions_section_may_name_the_person(folder, capsys, monkeypatch):
    monkeypatch.setenv("AGENT_TEAM_HUMAN", "Sam")
    body = BODY.format(pr="02", title="two").replace("## For the user", "## For Sam")
    spec(folder, "02", "1", needs="[01]", body=body)
    assert epic.main(["questions", str(folder), "--spec", "02"]) == 0
    out = capsys.readouterr().out
    assert "02.1 Keep the row?" in out and "questions for Sam in 1 specs" in out


@pytest.fixture
def fake_gh(tmp_path, monkeypatch):
    prs = tmp_path / "prs.json"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"open(r'{tmp_path / 'gh-args'}', 'w').write(' '.join(sys.argv[1:]))\n"
        f"sys.stdout.write(open(r'{prs}').read())\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:{__import__('os').environ['PATH']}")
    return prs


def test_status_marks_what_is_ready(folder, fake_gh, capsys):
    fake_gh.write_text(
        json.dumps(
            [
                {"number": 1, "state": "MERGED", "headRefName": "eq/01"},
                {"number": 2, "state": "MERGED", "headRefName": "eq/02"},
                {"number": 3, "state": "OPEN", "headRefName": "eq/04a"},
                {"number": 4, "state": "CLOSED", "headRefName": "eq/10"},
            ]
        )
    )
    assert epic.main(["status", str(folder), "--repo", "o/r", "--json"]) == 0
    rows = {r["pr"]: r for r in json.loads(capsys.readouterr().out)}
    assert rows["01"]["github"] == "merged" and not rows["01"]["ready"]
    assert (
        rows["10"]["github"] == "closed" and rows["10"]["ready"]
    )  # closed unmerged: build again
    assert rows["04a"]["github"] == "open" and not rows["04a"]["ready"]
    assert rows["04b"]["waiting_on"] == ["04a"]
    assert rows["05"]["waiting_on"] == [
        "04",
        "Tier 1",
        "#2005",
    ]  # 10 is not merged; #2005 unknown
    assert rows["40"]["ready"] is False  # held
    assert epic.main(["status", str(folder), "--repo", "o/r"]) == 0
    assert "7 specs: 2 merged, 1 open, 1 ready: 10" in capsys.readouterr().out


def test_status_reports_a_gh_failure_as_bad_input(
    folder, tmp_path, monkeypatch, capsys
):
    bindir = tmp_path / "nogh"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text("#!/bin/sh\necho 'HTTP 401' >&2\nexit 1\n")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    assert epic.main(["status", str(folder)]) == 2
    assert "gh pr list failed: HTTP 401" in capsys.readouterr().err
