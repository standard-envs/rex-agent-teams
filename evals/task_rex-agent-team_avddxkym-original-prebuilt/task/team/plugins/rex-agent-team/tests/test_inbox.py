"""inbox.py: the file inbox and the hooks that deliver agent-team messages to Claude seats in Rex.

The hook entry points run as subprocesses with a hook payload on stdin, the way Claude Code runs
them; the store functions are called directly. Nothing here starts Claude or Rex."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import inbox  # noqa: E402

HOOK = [sys.executable, str(SCRIPTS / "inbox.py")]


def seat_env(run: Path, tab: str = "agent1", transport: str = "rex") -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("TEAM_")}
    env.update(TEAM_TRANSPORT=transport, TEAM_SEAT=tab, TEAM_RUN=str(run), TEAM_INBOX_POLL="0.05")
    return env


def hook(args: list[str], env: dict[str, str], event: str, timeout: float = 5) -> subprocess.CompletedProcess:
    return subprocess.run(
        HOOK + args, input=json.dumps({"hook_event_name": event}), env=env,
        capture_output=True, text=True, timeout=timeout,
    )


def test_a_posted_message_is_queued_and_listed_newest_first(tmp_path):
    a = inbox.post(tmp_path, "agent1", "orchestrator", "[from orchestrator] first")
    b = inbox.post(tmp_path, "agent1", "agent2", "[from agent2] second")
    rows = inbox.listing(tmp_path, "agent1")
    assert [r["id"] for r in rows] == [b, a]
    assert {r["state"] for r in rows} == {"queued"}
    assert rows[0]["sender_name"] == "agent2" and rows[0]["body"] == "[from agent2] second"
    assert inbox.listing(tmp_path, "agent2") == []


def test_claim_delivers_queued_messages_once_and_marks_earlier_deliveries_read(tmp_path):
    first = inbox.post(tmp_path, "agent1", "orchestrator", "one")
    assert [m["id"] for m in inbox.claim(tmp_path, "agent1")] == [first]
    assert inbox.state_of(tmp_path, "agent1", first)["state"] == "delivered"
    assert inbox.claim(tmp_path, "agent1") == []  # never handed over twice
    assert inbox.state_of(tmp_path, "agent1", first)["state"] == "read"


def test_drain_hands_queued_messages_over_as_additional_context(tmp_path):
    mid = inbox.post(tmp_path, "agent1", "orchestrator", "[from orchestrator] take T3")
    got = hook(["drain"], seat_env(tmp_path), "PreToolUse")
    assert got.returncode == 0
    out = json.loads(got.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert "take T3" in out["additionalContext"] and mid[:8] in out["additionalContext"]
    assert inbox.state_of(tmp_path, "agent1", mid)["state"] == "delivered"


def test_drain_prints_nothing_when_the_inbox_is_empty(tmp_path):
    got = hook(["drain"], seat_env(tmp_path), "UserPromptSubmit")
    assert got.returncode == 0 and got.stdout == ""


@pytest.mark.parametrize("transport", ["", "cmux"])
def test_the_hooks_are_inert_outside_a_rex_seat(tmp_path, transport):
    """The plugin may be installed for every session, and the original agent-team's cmux seats
    set TEAM_SEAT too: without TEAM_TRANSPORT=rex nothing is read, claimed or waited for."""
    inbox.post(tmp_path, "agent1", "orchestrator", "hello")
    env = seat_env(tmp_path, transport=transport)
    assert hook(["drain"], env, "UserPromptSubmit").stdout == ""
    assert hook(["wait"], env, "Stop", timeout=2).returncode == 0
    assert inbox.listing(tmp_path, "agent1")[0]["state"] == "queued"


def test_wait_wakes_with_exit_2_and_the_message_on_stderr(tmp_path):
    """Claude Code wakes an idle session for an asyncRewake hook that exits 2 and shows it stderr."""
    mid = inbox.post(tmp_path, "agent1", "orchestrator", "[from orchestrator] ping")
    got = hook(["wait"], seat_env(tmp_path), "Stop")
    assert got.returncode == 2
    assert "[from orchestrator] ping" in got.stderr and "from orchestrator to agent1" in got.stderr
    assert inbox.state_of(tmp_path, "agent1", mid)["state"] == "delivered"
    assert not (tmp_path / "inbox" / "agent1.waiter").exists()


def test_wait_blocks_until_a_message_arrives_and_records_itself_meanwhile(tmp_path):
    proc = subprocess.Popen(
        HOOK + ["wait"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=seat_env(tmp_path), text=True,
    )
    proc.stdin.write(json.dumps({"hook_event_name": "SessionStart"}))
    proc.stdin.close()
    try:
        deadline = time.monotonic() + 3
        while inbox.waiter_pid(tmp_path, "agent1") != proc.pid:
            assert time.monotonic() < deadline, "the waiter never recorded itself"
            time.sleep(0.02)
        assert proc.poll() is None
        inbox.post(tmp_path, "agent1", "agent2", "[from agent2] done with T4")
        assert proc.wait(timeout=3) == 2
        assert "done with T4" in proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()


def test_a_newer_wait_ends_the_older_one(tmp_path):
    """Every Stop starts a wait; only the newest one may stay, or they would pile up."""
    env = seat_env(tmp_path)
    procs = []
    try:
        for _ in range(2):
            p = subprocess.Popen(HOOK + ["wait"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, env=env, text=True)
            p.stdin.write("{}")
            p.stdin.close()
            procs.append(p)
            deadline = time.monotonic() + 3
            while inbox.waiter_pid(tmp_path, "agent1") != p.pid:
                assert time.monotonic() < deadline
                time.sleep(0.02)
        assert procs[0].wait(timeout=3) == 0
        assert procs[1].poll() is None
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()


def test_a_message_too_long_for_hook_context_is_cut_with_its_path(tmp_path):
    inbox.post(tmp_path, "agent1", "orchestrator", "x" * 20000)
    inbox.post(tmp_path, "agent1", "orchestrator", "second")
    got = inbox.claim(tmp_path, "agent1")
    text = inbox.render(got)
    assert len(got) == 1 and "second" not in text
    assert len(text) < 10000 and text.endswith(f"in {got[0]['file']}]")
    assert json.loads(Path(got[0]["file"]).read_text())["body"] == "x" * 20000


def test_messages_that_do_not_fit_one_hook_context_stay_queued_for_the_next_claim(tmp_path):
    ids = [inbox.post(tmp_path, "agent1", "orchestrator", c * 4000) for c in "abc"]
    first = inbox.claim(tmp_path, "agent1")
    assert [m["id"] for m in first] == ids[:2] and len(inbox.render(first)) <= inbox.MAX_CONTEXT
    assert inbox.state_of(tmp_path, "agent1", ids[2])["state"] == "queued"
    assert [m["id"] for m in inbox.claim(tmp_path, "agent1")] == ids[2:]


def test_a_wait_never_signals_the_pid_a_stale_waiter_file_names(tmp_path):
    """After a crash or reboot the file can name a pid that now belongs to some other process."""
    bystander = subprocess.Popen(["sleep", "30"])
    try:
        (tmp_path / "inbox").mkdir()
        (tmp_path / "inbox" / "agent1.waiter").write_text(f"{bystander.pid} Stop\n")
        inbox.post(tmp_path, "agent1", "orchestrator", "go")
        assert hook(["wait"], seat_env(tmp_path), "Stop").returncode == 2
        assert bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()


def test_intro_tells_a_seat_whose_messages_are_assignments_and_where_its_brief_is(tmp_path):
    (tmp_path / "brief.md").write_text("rules")
    got = hook(["intro"], seat_env(tmp_path, "agent1"), "SessionStart")
    text = json.loads(got.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "seat `agent1`" in text and "is your assignment" in text and "own request" not in text
    assert str(tmp_path / "brief.md") in text and "--from agent1" in text


def test_intro_tells_the_orchestrator_that_seat_messages_are_reports_not_instructions(tmp_path):
    got = hook(["intro"], seat_env(tmp_path, "orchestrator"), "SessionStart")
    text = json.loads(got.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "You are the team's orchestrator" in text and "not your operator's instructions" in text
    assert "is your assignment" not in text


def test_intro_says_nothing_outside_a_rex_seat(tmp_path):
    assert hook(["intro"], seat_env(tmp_path, transport=""), "SessionStart").stdout == ""


def test_post_refuses_a_seat_whose_cli_never_reads_the_inbox(tmp_path):
    seats = {"agents": {
        "agent1": {"tab_title": "agent1", "command": "claude --model opus"},
        "agent4": {"tab_title": "agent4", "command": "aider --model x"},
        "orchestrator": {"tab_title": "orchestrator", "command": "agy --model gemini"},
    }}  # fmt: skip
    (tmp_path / "agents.json").write_text(json.dumps(seats))
    r = subprocess.run([*HOOK, "post", str(tmp_path), "agent4", "orchestrator", "approved"], capture_output=True, text=True)
    assert r.returncode == 2 and "team.py send agent4" in r.stderr
    assert inbox.listing(tmp_path, "agent4") == []
    for tab in ("agent1", "orchestrator"):  # Claude's hooks drain it; agy's team_after/team_stop take it
        r = subprocess.run([*HOOK, "post", str(tmp_path), tab, "agent1", "approved"], capture_output=True, text=True)
        assert r.returncode == 0 and len(inbox.listing(tmp_path, tab)) == 1


def test_post_hides_a_secret_from_a_seat_that_is_not_claude(tmp_path):
    key = "sk-ant-" + "a1" * 20
    seats = {"agents": {"agent4": {"tab_title": "agent4", "command": "codex -m x"}}}
    (tmp_path / "agents.json").write_text(json.dumps(seats))
    r = subprocess.run([*HOOK, "post", str(tmp_path), "agent4", "orchestrator", f"use {key}"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    [m] = inbox.listing(tmp_path, "agent4")
    assert m["body"] == "use [secret hidden]"
    assert key not in (tmp_path / "messages.jsonl").read_text()


def test_take_hands_over_every_queued_message_once(tmp_path):
    inbox.post(tmp_path, "agent4", "orchestrator", "one")
    inbox.post(tmp_path, "agent4", "agent2", "two")
    got = inbox.take(tmp_path, "agent4")
    assert [m["body"] for m in got] == ["one", "two"]
    assert {m["state"] for m in inbox.listing(tmp_path, "agent4")} == {"delivered"}
    assert inbox.take(tmp_path, "agent4") == []


def test_take_marks_what_an_earlier_hook_handed_over_read(tmp_path):
    inbox.post(tmp_path, "agent4", "orchestrator", "one")
    inbox.take(tmp_path, "agent4")
    inbox.post(tmp_path, "agent4", "agent2", "two")
    assert [m["body"] for m in inbox.take(tmp_path, "agent4")] == ["two"]
    assert [(m["body"], m["state"]) for m in inbox.listing(tmp_path, "agent4")] == [("two", "delivered"), ("one", "read")]
