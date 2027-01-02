"""The round loop's commands: board round, handoff, finding by number, reopen's cause, tickets that
stack, and a PR that moves its ticket to review."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import board
import roles
import store
from test_board_rules import ROSTER, b, card, run, tickets  # noqa: F401  (run is a fixture)

ORCH = ("--seat", "orchestrator")


@pytest.fixture
def pr(monkeypatch):
    """What GitHub says of every PR; a test changes it in place."""
    facts = {"merged": False, "rounds": 1, "lines": 40, "head": "abc123"}
    monkeypatch.setattr(board, "pr_facts", lambda number, cwd, repo: dict(facts))
    return facts


def started(run, seat="agent2", n=1, pr=None):
    """Ticket Tn, added and taken by `seat`, with its PR when given."""
    b(run, "add", f"work {n}", "--class", "build", *ORCH)
    assert b(run, "take", f"T{n}", "--seat", seat) == 0
    if pr:
        assert b(run, "put", f"T{n}", "--pr", str(pr), "--seat", seat) == 0


def merged(run, pr, rounds, tid="T1"):
    pr.update(merged=True, rounds=rounds)
    assert b(run, "outcome", tid, *ORCH) == 0


# ---------------------------------------------------------------------------------------- rounds


def test_only_a_fix_round_lowers_the_grade(run, pr):
    started(run, pr=7)
    for cause in ("spec", "rebase", "fix", "note", "repeat"):
        assert b(run, "round", "T1", cause, "what it was about", *ORCH) == 0
    merged(run, pr, rounds=6)
    t = tickets(run)["T1"]
    assert (t["grade"], t["points"]) == ("B", 3)
    assert t["reason"] == "6 rounds (1 fix, 1 spec, 1 rebase, 1 note, 1 repeat)"


def test_a_round_is_charged_to_the_seat_that_held_the_ticket_then(run, pr):
    started(run, pr=7)
    b(run, "round", "T1", "fix", "a wrong query", *ORCH)
    b(run, "reassign", "T1", "agent1", "a redesign", *ORCH)
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    merged(run, pr, rounds=2)
    assert [i["grade"] for i in card(run, "agent1")["items"]] == ["A"]
    e = [e for e in board.read_events(run)[0] if e["op"] == "round"][0]
    assert (e["pr"], e["head"], e["for_seat"], e["model"]) == (7, "abc123", "agent2", "sonnet")


def test_a_round_is_refused_when_its_ticket_changes_hands_during_the_read(run, monkeypatch):
    def slow(number, cwd, repo):
        b(run, "reassign", "T1", "agent1", "a redesign", *ORCH)
        b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
        return {"merged": False, "rounds": 1, "lines": 40, "head": "abc123"}

    started(run, pr=7)
    monkeypatch.setattr(board, "pr_facts", slow)
    assert b(run, "round", "T1", "fix", "a wrong query", *ORCH) == 1
    assert [e for e in board.read_events(run)[0] if e["op"] == "round"] == []


def test_a_round_nobody_recorded_costs_as_it_always_did_and_cards_names_the_pr(run, pr, capsys):
    started(run, pr=7)
    b(run, "round", "T1", "spec", "the spec was wrong", *ORCH)
    merged(run, pr, rounds=4)
    assert tickets(run)["T1"]["grade"] == "C"  # two of the three later rounds have no cause
    capsys.readouterr()
    assert b(run, "cards") == 0
    out = capsys.readouterr().out
    assert "PR 7 (T1): 2 rounds missing from the record" in out
    assert "| 7 | T1 | agent2 | merged | 4 | agent2: 1 spec |" in out


def test_an_open_pr_shows_its_rounds_and_a_clean_first_pass_is_one(run, pr, capsys):
    started(run, pr=7)
    started(run, seat="agent1", n=2, pr=8)
    b(run, "round", "T2", "fix", "a missed case", *ORCH)
    pr["rounds"] = 2
    capsys.readouterr()
    assert b(run, "cards") == 0
    out = capsys.readouterr().out
    assert "| 7 | T1 | agent2 | open | 1 | none recorded |" in out
    assert "| 8 | T2 | agent1 | open | 2 | agent1: 1 fix |" in out
    assert "PR 7 (T1): 1 round missing from the record" in out and "PR 8 (T2)" not in out
    assert "Rounds by PR" in (run / "board.html").read_text()


def test_cards_says_which_pr_github_would_not_answer_for(run, monkeypatch, capsys):
    def down(number, cwd, repo):
        raise board.BoardError("GitHub is down")

    monkeypatch.setattr(board, "pr_facts", down)
    started(run, pr=7)
    assert b(run, "round", "T1", "fix", "a missed case", *ORCH) == 0  # recorded without its head
    capsys.readouterr()
    assert b(run, "cards") == 0
    out = capsys.readouterr().out
    assert "Not compared with GitHub: PR 7 (GitHub is down)" in out and "No rounds missing" not in out


def test_only_a_chief_records_a_round_and_only_on_a_ticket_with_a_pr(run, pr, capsys):
    started(run)
    assert b(run, "round", "T1", "fix", "x", *ORCH) == 2
    b(run, "put", "T1", "--pr", "7", "--seat", "agent2")
    assert b(run, "round", "T1", "fix", "x", "--seat", "agent2") == 1


def test_a_teams_run_shows_its_own_grade_apart_from_all_time(fake_pg, pr, monkeypatch):
    monkeypatch.setenv("BOARD_LIVE", "0")
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    cards = []
    for i, name in enumerate(("one", "two"), 1):
        r = fake_pg(name, ROSTER)
        b(r, "add", "work", *ORCH)
        tid = list(tickets(r))[-1]
        b(r, "take", tid, "--seat", "agent2")
        b(r, "put", tid, "--pr", str(i), "--seat", "agent2")
        if i == 1:
            b(r, "round", tid, "fix", "a missed case", *ORCH)
        merged(r, pr, i, tid)
        events = board.read_events(r)[0]
        cards.append(board.cards(events, board.fold(events), store.store_for(r).run_id))
    second = cards[1]["seats"]["agent2"]
    assert (second["run_graded"], second["graded"]) == (1, 2)
    assert [p["this_run"] for p in cards[1]["prs"]] == [False, True]


# -------------------------------------------------------------------------------------- handoffs


def test_a_handoff_shows_under_its_ticket_and_to_the_next_seat(run, capsys):
    started(run)
    assert b(run, "handoff", "T1", "half done; tests left; run them", "--seat", "agent2") == 0
    for view in ("board.md", "board.html"):
        assert "agent2: half done; tests left; run them" in (run / view).read_text()
    b(run, "drop", "T1", "out of time", "--seat", "agent2")
    capsys.readouterr()
    b(run, "take", "T1", "--seat", "agent1")
    assert "last handoff: " in capsys.readouterr().out


def test_handoff_alone_writes_the_issue_and_names_the_tickets_with_none(run, capsys):
    started(run)
    started(run, seat="agent1", n=2)
    b(run, "add", "later", *ORCH)
    b(run, "block", "T2", "which colour?", "--human", "--seat", "agent1")
    b(run, "handoff", "T1", "half done", "--seat", "agent2")
    capsys.readouterr()
    assert b(run, "handoff") == 0
    out = capsys.readouterr().out
    assert "half done" in out and "**T3** later" in out and "**T2** which colour?" in out
    assert "No handoff yet: T2\n" in out


def test_handoff_seat_prints_that_seats_history(run, capsys):
    started(run)
    started(run, seat="agent1", n=2)
    b(run, "note", "T1", "red test written", "--seat", "agent2")
    capsys.readouterr()
    assert b(run, "handoff", "--seat", "agent2") == 0
    out = capsys.readouterr().out
    assert "T1: red test written" in out and "T2" not in out


# -------------------------------------------------------------------------------------- findings


def test_findings_are_picked_by_number_so_one_cause_keeps_one_name(run, capsys):
    started(run, pr=7)
    started(run, seat="agent1", n=2)
    assert b(run, "finding", "T1", "quoting", "--seat", "agent2") == 0  # the run's first class
    assert b(run, "finding", "T2", "Quoting of names", "--seat", "agent1") == 1
    assert "1. quoting" in capsys.readouterr().err
    assert b(run, "finding", "T2", "race", "--new", "two writers", "--seat", "agent1") == 0
    capsys.readouterr()
    assert b(run, "finding", "T2") == 0
    out = capsys.readouterr().out
    assert out.startswith("on T2 (1 active): 2. race (1)\n1. quoting\n2. race (1 on T2)\n")
    assert b(run, "finding", "T2", "9", "--seat", "agent1") == 2
    # a batch recorded from one listing: each number still means the class it was listed with
    assert b(run, "finding", "T1", "2", "--seat", "agent2") == 0
    assert b(run, "finding", "T2", "1", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["findings"] == ["quoting", "race"]
    assert tickets(run)["T2"]["findings"] == ["race", "quoting"]
    assert b(run, "finding", "T2", "2", "--seat", "agent1") == 0
    assert tickets(run)["T2"]["stop"] == "race"


def test_a_card_shows_a_class_a_seat_has_had_on_two_tickets(run):
    started(run, pr=7)
    started(run, n=2, pr=8)
    b(run, "finding", "T1", "quoting", *ORCH)
    b(run, "finding", "T2", "1", *ORCH)
    assert card(run, "agent2")["repeats"] == {"quoting": ["T1", "T2"]}
    assert "agent2 repeats 'quoting': T1, T2" in (run / "board.md").read_text()
    e = [e for e in board.read_events(run)[0] if e["op"] == "finding"][0]
    assert (e["for_seat"], e["pr"]) == ("agent2", 7)


# ------------------------------------------------------------------------- starting and closing


def test_take_names_the_rulings_and_the_skills_for_the_ticket(run, capsys):
    b(run, "add", "look it up", "--class", "research", *ORCH)
    capsys.readouterr()
    b(run, "take", "T1", "--seat", "agent3")
    out = capsys.readouterr().out
    assert f"rulings: {run / 'brief.md'}" in out
    assert "everyone/seat-basics" in out and "research/research-brief" in out
    assert "builder/review-findings" not in out


@pytest.mark.parametrize("cls", [None, "build", "database", "qa", "research"])
def test_every_skill_a_ticket_names_is_there(cls):
    assert [s for s in roles.skills(cls) if not (roles.SKILLS / s / "SKILL.md").is_file()] == []


def test_a_named_ticket_stacks_on_one_in_review(run, capsys):
    started(run)
    b(run, "add", "on top", "--class", "build", "--needs", "T1", *ORCH)
    assert b(run, "take", "T2", "--seat", "agent1") == 1  # T1 has no PR yet
    b(run, "put", "T1", "--pr", "7", "--seat", "agent2")
    assert b(run, "take", "--seat", "agent1") == 1  # picked by itself, it still waits
    capsys.readouterr()
    assert b(run, "take", "T2", "--seat", "agent1") == 0
    assert "stacked on T1, in review: PR 7" in capsys.readouterr().out


def test_a_qa_ticket_never_stacks(run):
    (run / "team.toml").write_text("[steps.qa]\nrung = \"LOW\"\n[steps.build]\nrung = \"LOW\"\n")
    started(run, pr=7)
    b(run, "add", "check it", "--class", "qa", "--needs", "T1", *ORCH)
    assert b(run, "take", "T2", "--seat", "agent1") == 1


def test_recording_a_pr_moves_the_ticket_to_review_and_put_still_works(run):
    started(run)
    assert b(run, "note", "T1", "PR up", "--pr", "7", "--seat", "agent1") == 0
    assert tickets(run)["T1"]["state"] == "taken"  # another seat's note moves nothing
    assert b(run, "note", "T1", "PR up", "--pr", "7", "--seat", "agent2") == 0
    t = tickets(run)["T1"]
    assert (t["state"], t["owner"], t["pr"]) == ("review", "agent2", 7)
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent2") == 0
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent3") == 1
    assert tickets(run)["T1"]["state"] == "review"
    assert card(run, "agent2")["put"] == 1


def test_a_ticket_in_review_can_be_blocked_by_its_owner_or_a_chief(run):
    started(run, pr=7)
    assert b(run, "block", "T1", "waits on a ruling", "--seat", "agent1") == 1
    assert b(run, "block", "T1", "waits on a ruling", *ORCH) == 0
    assert tickets(run)["T1"]["state"] == "blocked"


@pytest.mark.parametrize("defect,grades", [((), []), (("--defect",), ["F"])])
def test_reopening_costs_the_grade_only_for_a_defect(run, defect, grades):
    started(run, pr=7)
    assert b(run, "reopen", "T1", "QA was never run", *defect, *ORCH) == 0
    assert [i["grade"] for i in card(run, "agent2")["items"]] == grades


def test_a_merged_pr_keeps_its_grade_when_its_ticket_is_reopened_for_no_defect(run, pr):
    started(run, pr=7)
    b(run, "round", "T1", "fix", "a missed case", *ORCH)
    merged(run, pr, rounds=2)
    b(run, "reopen", "T1", "more was asked for", *ORCH)
    b(run, "take", "T1", "--seat", "agent1")
    b(run, "put", "T1", "--pr", "8", "--seat", "agent1")
    merged(run, pr, rounds=1)

    def grades(seat):
        got = card(run, seat)
        return got["merged"], [i["grade"] for i in got["items"]]

    assert (grades("agent2"), grades("agent1")) == ((1, ["B"]), (1, ["A"]))
    b(run, "reopen", "T1", "it broke", "--defect", *ORCH)  # the second attempt's own F
    assert (grades("agent2"), grades("agent1")) == ((1, ["B"]), (0, ["F"]))


def test_a_reopen_from_before_causes_is_still_an_f(run):
    started(run, pr=7)
    b(run, "reopen", "T1", "it broke", *ORCH)
    events = [{k: v for k, v in e.items() if k != "cause"} for e in board.read_events(run)[0]]
    items = board.cards(events, board.fold(events))["seats"]["agent2"]["items"]
    assert [i["grade"] for i in items] == ["F"]


def test_generated_brief_registers_the_checkout_and_asks_for_scope_at_stop_two(tmp_path):
    import team

    team.write_templates(tmp_path)
    brief = (tmp_path / "brief.md").read_text()
    assert '--worktree "$(git rev-parse --show-toplevel)"' in brief
    assert "scope and revision" in brief.split("**Stop 2,")[1]
    assert brief.count("pi mcp list") == brief.count("pi mcp list | grep tools:") == 1  # unfiltered, it prints a key


def test_server_approval_runs_the_change_before_checking_readiness():
    """The server checklist needs real-run evidence before the slow-bot override."""
    guide = (roles.SKILLS / "server-b/references/merge-and-wrapup.md").read_text()
    approval = guide.split("## Approving")[1].split("## Merging")[0]
    assert approval.index("run the change for real") < approval.index("board ready")
    assert "board ran" in approval


@pytest.mark.parametrize("skill, phrases", [
    ("everyone/seat-basics", ["scratch", "tested head", "comments", "commit messages", "rendered body", "rateLimit", "detached checkout", "/dev/null", "process id you saved",
                               "a variable the same line sets once", "mktemp -d -p $HOME/.cache/<ID>", "ask its interpreter", "Run it as a command of its own",
                               "type its name", "refuses a delete by pattern",
                               "as a standalone command", "worktree created in an earlier run", "team send --log", "41 characters", "inner shell", "edited test files",
                               "board bg -- gh run watch -i 60", "pr-queue", "board bg -- sleep", "CPU-stress", "Write` tool",
                               "bash -x", "set -x", "&& kill", "stubbed probe",
                               "team send <seat> - <<'EOF'", "concurrency or cancellation test", "trap` before `wait", "multi-test suites through `board bg`",
                               "drain its output streams", "explicit readiness probe", "<cmd> --help",
                               "--allow-escape-sequences", "actions/jobs/<id>/logs",
                               "prospective verification claims", "pre-push hook passed", "verified by GitHub review bots",
                               "env | grep", "bash -c 'compgen -e' | grep", "companion or secondary repository",
                               "Partial read", "ByteOffset", "explicit edited file paths", "git add ."]),
    ("everyone/context-check", ["For each sentence you added or changed", "file:line of every condition", "name the function that owns it",
                                "then the repo's own docs", "say where you looked", "a difference from them is theirs to approve",
                                "actually applied", "observed failing the test's assertion", "ReferenceError",
                                "git diff --numstat", "[ERROR]", "migration or schema guard", "case-insensitively",
                                "CAP_NET_ADMIN", "companion host listed in `brief.md`", "re-read every cited production and test `file:line` range at the final commit SHA",
                                "never report a `board bg` run green before its completion message arrives and its log is opened",
                                "read the ticket text, every comment, its last handoff line, its spec, and this run's rulings first",
                                "neither the spec nor the rulings mark the ticket offline or local-only"]),
    ("orchestrator/orchestrator-loop", ["df -Pk /", "unfiltered", "visible ranges", "same head", "summary says its review failed", "exclusions", "board ready <pr> --without <bot>", "review the whole diff yourself", "board worktree-rm", "--base <the branch below>", "read the live issue", "ends on the user's word", "builder/review-findings", "three questions",
                                       "takes it out of the PR", "read each point at its link", "titled `QUESTION: <the question in plain words>`", "Merge no migration PR", "write the order once",
                                       "carried-over open PRs", "reshapes production code to fit one eval", "UI-only workaround", "one shared helper or shared fixture at Stop 1",
                                       "local pre-push hook results from GitHub checks", "automated score from the stated pass rule", "Verify remote branches and PR state directly",
                                       "add no build ticket for it until they have said yes", "Write their words whole, with nothing added", "At their second correction of the same work",
                                       "replaces the question", "Put the hold on the Pick-up-here issue", "What you told a seat to do is 'asked'", "never its rung",
                                       "A reading that a plan will rest on", "names no doc of the repo",
                                       "cut -c", "saved-output preview", "--word-diff=plain", "recorded `board ran` SHA",
                                       "pre-push gate lock", "release/publish tag", "sentence 1", "sibling repo", "approved to push",
                                       "board drop", "review receipt",
                                       "exact worktree root", "bootstrap script", "board put <id> --done", "inherited worktree",
                                       "companion-repo test, staging, migration, typecheck, and hook-workaround commands",
                                       "Never dismiss a Minder `quiet` alert with bare `ok`",
                                       "two consecutive Minder cycles with at least half of worker seats idle",
                                       "filesystem/symlink/archive security boundaries",
                                       "async cache/draft invalidation state machines",
                                       "Configure `review_fallback` in `team.toml`",
                                       "team send <seat> - <<'EOF'",
                                       "stateful interactive UI controls", "mock-database semantics", "Resolve answered review threads on GitHub before running `team assign`",
                                       "board outcome <ticket> [--repo OWNER/NAME]", "no extra status word",
                                       "Inspect every skipped test reported at Stop 2 when a diff touches firewall",
                                       "Open and read the actual `ran/` log file (never `ls` alone)",
                                       "Copy GitHub review thread IDs (`PRRT_...`) verbatim",
                                       "prove one thin vertical slice against the actual downstream consumer",
                                       "leave seats idle rather than inventing overlapping offline mock probes or side work",
                                       "never take or author build PRs as the orchestrator while a qualified worker seat exists",
                                       "Keep medium and weak seats off core architecture and multi-surface feature PRs",
                                       "Never run `git pull`, `git merge`, or `git checkout` in the shared root checkout",
                                       "the diff holds work the approved plan did not",
                                       "last observed execution boundary",
                                       "Publish user-facing traces or architecture docs to the tracker",
                                       "check `pgrep` with a bracketed ticket/worktree pattern",
                                       "tail $(ls ...)", "unexpectedly backgrounds", "queued inbox messages stop arriving",
                                       "git range-diff", "head -n", "prior round's diff read",
                                       "multiple deploy or CI runs", "recorded worktree path", "$RUN-<slug>",
                                       "`board add` has no `--why` flag", 'team log orchestrator "<event>" "<detail>"',
                                       "`max_pr_lines` is a ceiling, not a target",
                                       "shared seed or index file", "Partial read", "board answer",
                                       "Copy a merged PR's letter grade and round count directly from `board outcome`",
                                       "without reading its job log", "bwrap",
                                       "never open one for a review-bot question already settled by the user's ticket or approved plan",
                                       "read the Pick-up-here issue's and linked issue's live comments on wake",
                                       "read-only timing breakdown of hot stages",
                                       "opposing review bots oscillate",
                                       "alerts `>= 5` findings since redesign",
                                       "model-looping error on a ticket already in multi-round rework",
                                       "explicitly approve building it or tell you not to ask",
                                       "check the run's tracker project for remaining open unblocked issues",
                                       "covers only itself, its sub-issues and what they need",
                                       "never joins without the user's yes",
                                       "`board finding <id>` shows 2+ classes hitting one helper",
                                       "read those findings in the PR's reviews, or before the PR in the seat's Stop 2 diff file",
                                       "If every cause differs, record nothing",
                                       "At a seat's second hold on the same ticket, give the ticket to another free seat on that rung",
                                       "Split a PR instead of approving or line-golfing it when `board size` refuses over `max_pr_lines`",
                                       "(on a stacked PR, `--base <the branch below>`)",
                                       "gh pr list --limit 100 --json number,files",
                                       "FIX_ROUNDS_ALERT",
                                       "pre-PR or post-PR"]),
    ("orchestrator/plan-epic", ["800 changed lines outside tests and lockfiles"]),
    ("builder/review-findings", ["disposable", "inherited Git", "failed directory change", "reviewing", "stalled", "slow bot", "conflict", "No finding is built or passed by default", "Reproducing it with made-up input is not enough", "does a real user, a real tool or an unattended run cause it", "Three times yes: fix it in its PR with a test", "A finding is valid when all three answers are yes", "one that reproduces but fails a question in step 2 is invalid", "Answer a point without a thread",
                                 "declining a bot finding that will otherwise be re-raised", "one-line comment at the flagged line",
                                 "multi-part review finding separately", "unhandled exception", "surviving mutation",
                                 "exercise every distinct caller path", "practical feature-behavior tests",
                                 "repos/OWNER/NAME/pulls/comments/<comment_id>", "-F body=@<file>",
                                 "AGENTS.md", "bwrap",
                                 "summarizes this ticket's active classes at the top with their numbers",
                                 "Name each class by the shared mechanism",
                                 "never one `--new` class per symptom line"]),
    ("qa/live-qa", ["$HOME/.cache/lane-browser/$TEAM_SEAT/", "NOT CHECKED", "board handoff",
                    "Offline scratch probes under `$HOME/.cache` never substitute for verifying the live or real execution path",
                    "stop rather than stacking overlapping offline scratch probes",
                    "build tracker issues close at merge",
                    "open a new tracker issue"]),
    ("orchestrator/save-tokens", ["write `ok` and nothing else", "never to say that nothing has"]),
    ("everyone/wind-down", ["creator", "board worktree-rm", "before reassignment", "board left", "project description", "issue comments", "read back",
                            "worktree created in an earlier run", "lane-browser", "background databases in an uncut process list", "every mistake row of the run",
                            "Write each agreed change verbatim under 'Plugin change' in the handoff",
                            "not in parallel with another tool call that names the ticket id or path",
                            "`board handoff --seat <you>` prints your numbered mistake rows for this run",
                            "pre-push hook refuses an unreviewed `*-held` recovery push", "do not retry",
                            "run `git status --short` in the main root checkout as well as every companion repository root before `lane-commits end` and `lane-done`",
                            "untracked test or cache artifacts (such as `.vitest/`)"]),
    ("qa/live-qa", ["`lane-browser run-code` runs in Node", "page.evaluate", "Scroll lazy-loaded page sections into view or open their tab",
                    "verified route or tab navigation path", "rather than guessing URLs"]),
])
def test_seats_get_the_review_and_handoff_checks(skill, phrases):
    text = " ".join((roles.SKILLS / skill / "SKILL.md").read_text().split())
    for phrase in phrases:
        assert phrase in text
    if skill == "orchestrator/orchestrator-loop":
        assert "integration owner" not in text and "after recovery" not in text
    if skill == "everyone/seat-basics":
        assert "goes in the same command" not in text  # a claim written before its result is there
    if skill == "builder/review-findings":
        assert "twenty minutes" not in text and "20 minutes" not in text
    if skill == "orchestrator/plan-epic":
        assert "1,500" not in text


def test_team_template_caps_pr_size_at_800_lines():
    settings = tomllib.loads((SCRIPTS.parent / "templates/team-run/team.toml").read_text())
    assert settings["max_pr_lines"] == 800


def test_no_seat_is_sent_to_change_the_plugin_itself():
    plugin = SCRIPTS.parent
    told = [*(plugin / "skills").rglob("*.md"), *(plugin / "templates").rglob("*.md"), plugin / "docker-sandbox-environments/sandbox.md"]
    for path in told:
        text = " ".join(path.read_text().split())
        assert "plugin PR" not in text and "into the plugin" not in text and "the wind-down may add" not in text, path


@pytest.mark.parametrize("path", ["skills/orchestrator/orchestrator-loop/SKILL.md", "skills/orchestrator/plan-epic/SKILL.md", "templates/epic/00-README.md"])
def test_a_changed_agreement_waits_for_the_users_yes(path):
    text = " ".join((SCRIPTS.parent / path).read_text().split())
    assert "A correction that changes what the user agreed to waits for their yes" in text


@pytest.mark.parametrize("brief", ["rex-agent-team/templates/team-run", "rex-agent-team/templates/alert-triage", "rex-issue-lanes/templates/lanes"])
def test_every_brief_has_the_same_push_rules(brief):
    text = (SCRIPTS.parents[1] / brief / "brief.md").read_text()
    assert "docs or contract check when it takes under a minute" in text and "Commit nothing in that worktree" in text


def test_the_worth_section_calls_style_and_rename_findings_not_valid():
    path = roles.SKILLS / "builder/review-findings/references/code-quality.md"
    text = " ".join(path.read_text().split())
    phrase = ("A style preference, a rename across untouched files "
              "or a speculative edge the spec rules out is not valid under step 2")
    assert phrase in text
    assert "Mock-database semantics" in text and "offline scratch proof" in text


def test_a_lane_asks_in_slack_and_waits_five_hours_before_it_ends():
    def text(path):
        return " ".join((SCRIPTS.parent / path).read_text().split())

    loop = text("skills/orchestrator/orchestrator-loop/SKILL.md")
    assert "only a question you block yourself, without `--keep`, reaches them in Slack" in loop
    assert "Told to ask one at a time, ask the next once the last is answered or an hour old." in loop
    assert "five hours after your last question to the user" in loop and "never hold a lane open" in loop
    ending = text("skills/everyone/wind-down/SKILL.md")
    assert "run `board bg <ASK id> -- sleep 18000` and end your turn" in ending
    assert "from the last one asked" in ending
    assert "only its own questions reach them in Slack" in text("skills/everyone/seat-basics/SKILL.md")
    # the lane's brief and the Mac's nudge give the same order
    assert "give them five hours to answer first" in text("docker-sandbox-environments/sandbox.md")
    nudge = text("docker-sandbox-environments/lane")
    assert "on a question the user has had for five hours" in nudge
    assert "If only newer questions to the user are left, keep waiting for the answer." in nudge


def test_a_plan_that_tickets_cite_is_saved_whole_and_its_text_read_back():
    skill = " ".join((roles.SKILLS / "everyone/wind-down/SKILL.md").read_text().split())
    orchestrator = skill.split("## The orchestrator", 1)[1]
    assert "Redact secrets before writing and read back every saved update's text" in orchestrator
    assert "Save a plan that tickets cite whole, in parts if needed, or put each cited section in its ticket" in orchestrator
    assert "never points at it in place of the finding" in skill


def test_lane_cleanup_protects_open_work():
    lane = SCRIPTS.parent / "docker-sandbox-environments"
    for path in ("sandbox.md", "docs/problems.md"):
        text = (lane / path).read_text()
        assert "board scratch-rm" in text and "dirty" in text and "merged" in text
    sandbox = " ".join((lane / "sandbox.md").read_text().split())
    for phrase in ("docker-ce", "dockerd", "/var/lib/docker", "iptables", "overlayfs", "$HOME/.cache/lane-browser/$TEAM_SEAT/", "usage.tsv", "/sys/fs/cgroup/memory.max"):
        assert phrase in sandbox
    start_team = " ".join((SCRIPTS.parent / "commands/start-team.md").read_text().split())
    assert "usage.tsv" in start_team and "cgroup" in start_team
    problems = (lane / "docs/problems.md").read_text()
    assert "df -Pk /" in problems and "failed write" in problems


def test_edited_skills_stay_within_word_budget():
    assert len((roles.SKILLS / "builder/review-findings/SKILL.md").read_text().split()) <= 1478
    assert len((roles.SKILLS / "qa/live-qa/SKILL.md").read_text().split()) <= 1318
    loop = roles.SKILLS / "orchestrator/orchestrator-loop/SKILL.md"
    assert len(loop.read_text().split()) <= 7475
    assert loop.stat().st_size <= 46_080  # what Antigravity reads in one call: a lead got it cut (2026-12-29)
