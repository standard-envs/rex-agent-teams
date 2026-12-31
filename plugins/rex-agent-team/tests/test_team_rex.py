"""team.py over Rex (status, send, clear, peek, inbox, the own-block guard, discover --rex), driven
through a fake `rex` first on PATH. Claude seats get their messages through the run's inbox; the
test's sleep stands in for the seat's inbox hook taking a message while send waits."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import board  # noqa: E402
import holds  # noqa: E402
import inbox  # noqa: E402
import minder  # noqa: E402
import store  # noqa: E402
import team as ht  # noqa: E402

# Records every call to calls.jsonl. capture serves screens/<block>.txt (exit 1 for blocks in
# `missing`); `block call ... program_status` serves status/<block> as the seat's own record (no
# file: no records) and `process` its foreground, the shell for blocks in `exited`; send-key enter on a block in `starts` makes its screen busy and its status
# working; ls and session inspect serve ls.json and inspect.json.
FAKE_REX = r"""#!{python}
import json, os, sys
from pathlib import Path

state = Path(os.environ["FAKE_REX_STATE"])
argv = sys.argv[1:]
with (state / "calls.jsonl").open("a") as f:
    f.write(json.dumps(argv) + "\n")
if argv[:1] == ["-S"]:
    argv = argv[2:]

def listed(name):
    p = state / name
    return p.read_text().split() if p.exists() else []

def block():
    return argv[argv.index("-b") + 1] if "-b" in argv else ""

cmd = argv[0]
if cmd == "capture":
    if block() in listed("missing"):
        sys.stderr.write(f'Error: block target "{block()}" not found\n')
        sys.exit(3)
    p = state / "screens" / (block() + ".txt")
    sys.stdout.write(p.read_text() if p.exists() else "> \n")
elif cmd == "block" and argv[1] == "call" and "program_status" in argv:
    p = state / "status" / block()
    recs = [{"state": p.read_text().strip(), "app": "claude-code"}] if p.exists() else []
    recs.append({"id": "sub1", "state": "working", "app": "claude-code"})  # a subagent's record
    print(json.dumps({"records": recs if p.exists() else []}))
elif cmd == "block" and argv[1] == "call" and "process" in argv:
    fg = {"pid": 10, "name": "zsh"} if block() in listed("exited") else {"pid": 50, "name": "claude"}
    parents = [{"pid": 1, "name": "login"}] if fg["pid"] == 10 else [{"pid": 10, "name": "zsh"}]
    print(json.dumps({"child": {"pid": 1}, "foreground": fg, "ancestors": parents}))
elif cmd == "send":
    pass
elif cmd == "send-key":
    if block() in listed("starts") and "enter" in argv:
        (state / "screens" / (block() + ".txt")).write_text(os.environ["FAKE_REX_BUSY"])
        (state / "status").mkdir(exist_ok=True)
        (state / "status" / block()).write_text("working")
elif cmd == "ls":
    sys.stdout.write((state / "ls.json").read_text())
elif cmd == "session" and argv[1] == "inspect":
    sys.stdout.write((state / "inspect.json").read_text())
else:
    sys.exit(3)
"""

IDLE = "earlier output\n\n> \n  ? for shortcuts\n"
CODEX_BUSY = "output\n\n  gpt-6.2-sol high · Working · ~/x\n"
B = {n: f"block:0000-{n}" for n in ("orch", "opus1", "codex1")}
ROSTER = {
    "run": "mac-1",
    "transport": "rex",
    "session": "session:0000-s",
    "agents": {
        "orchestrator": {"tab_title": "orchestrator", "role": "orchestrator", "block": B["orch"], "command": "claude"},
        "opus1": {"tab_title": "opus1", "block": B["opus1"], "model": "opus", "command": "claude"},
        "codex1": {"tab_title": "codex1", "block": B["codex1"], "model": "codex", "command": "codex"},
    },
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = tmp_path / "rex-state"
    (state / "screens").mkdir(parents=True)
    (state / "status").mkdir()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "rex"
    fake.write_text(FAKE_REX.replace("{python}", sys.executable))
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_REX_STATE", str(state))
    monkeypatch.setenv("FAKE_REX_BUSY", CODEX_BUSY)
    for var in ("TEAM_REX", "TEAM_RUN", "TEAM_FROM", "TEAM_SEAT", "TEAM_PAUSE", "TEAM_VERIFY_WAIT", "REX_BLOCK"):
        monkeypatch.delenv(var, raising=False)
    run = tmp_path / "run"
    run.mkdir()
    (run / "agents.json").write_text(json.dumps(ROSTER))
    return type("Env", (), {"state": state, "run": run, "tmp": tmp_path})


def calls(env):
    f = env.state / "calls.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def typed(env):
    return [c for c in calls(env) if c[0] in ("send", "send-key")]


def status(env, block, st):
    (env.state / "status" / block).write_text(st)


def team(env, *argv, sleep=None):
    return ht.main(["--run", str(env.run), *argv], sleep=sleep or (lambda s: None))


def test_status_reads_claude_from_program_status_and_codex_from_its_screen(env, capsys):
    status(env, B["orch"], "idle")
    status(env, B["opus1"], "working")
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(CODEX_BUSY)
    assert team(env, "status") == 0
    out = capsys.readouterr().out
    assert "orchestrator  idle" in out and "opus1         busy" in out and "codex1        busy" in out


def test_non_claude_rex_seats_ignore_stale_program_status_and_wake_from_error_prompt(env, monkeypatch, capsys):
    with_agy(env)
    status(env, B["opus1"], "working")
    status(env, "block:0000-agy1", "working")
    status(env, B["codex1"], "working")
    err_prompt = "⚠ There was a network issue connecting to the server, please try again.\n" + AGY_PROMPT
    (env.state / "screens" / "block:0000-agy1.txt").write_text(err_prompt)
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(IDLE)
    assert team(env, "status") == 0
    out = capsys.readouterr().out
    assert "opus1         busy" in out and "agy1          idle" in out and "codex1        idle" in out

    monkeypatch.setenv("FAKE_REX_BUSY", "⣾  Reading file...\n" + AGY_PROMPT)
    (env.state / "starts").write_text("block:0000-agy1")
    assert team(env, "send", "agy1", "continue T1", "--from", "orchestrator") == 0
    assert "(typed, started)" in capsys.readouterr().out
    assert [c[-1] for c in typed(env)][-2:] == ["[from orchestrator] continue T1", "enter"]
    assert inbox.listing(env.run, "agy1") == []

    # Boundary: an active agy seat is still busy from its screen even when program_status says idle
    status(env, "block:0000-agy1", "idle")
    (env.state / "screens" / "block:0000-agy1.txt").write_text("⣾  Reading file...\n" + AGY_PROMPT)
    assert team(env, "status") == 0
    assert "agy1          busy" in capsys.readouterr().out


def test_a_prompt_open_in_a_claude_seat_shows_as_blocked(env, capsys):
    status(env, B["opus1"], "blocked")
    team(env, "status")
    assert "opus1         blocked" in capsys.readouterr().out


def test_a_closed_block_is_missing(env, capsys):
    (env.state / "missing").write_text(B["codex1"])
    assert team(env, "status") == 1
    assert "codex1        missing" in capsys.readouterr().out


def test_send_to_an_idle_claude_goes_to_its_inbox_and_nothing_is_typed(env, capsys):
    status(env, B["opus1"], "idle")
    took = []
    def hook_takes_it(_seconds):  # the seat's inbox wait claims the message while send waits
        took.extend(inbox.claim(env.run, "opus1"))
    assert team(env, "send", "opus1", "take T3", "--from", "orchestrator", sleep=hook_takes_it) == 0
    assert "sent to opus1 (message" in capsys.readouterr().out
    assert [m["body"] for m in took] == ["[from orchestrator] take T3"]
    assert typed(env) == []


KEY_IN_TEXT = "sk-ant-" + "b2" * 20


def test_send_to_an_idle_claude_without_the_hooks_types_it_and_how_to_restart(env, capsys):
    status(env, B["opus1"], "idle")
    (env.state / "starts").write_text(B["opus1"])
    assert team(env, "send", "opus1", f"take T3 {KEY_IN_TEXT}") == 0
    assert "(typed, started)" in capsys.readouterr().out
    line, enter = [c[-1] for c in typed(env)]
    assert line.startswith("[from orchestrator] take T3 [secret hidden] ") and enter == "enter"
    assert line.endswith("up-arrow to this pane's launch line and add `--resume <session id>`.")
    assert [m["state"] for m in inbox.listing(env.run, "opus1")] == ["delivered"]  # its hooks, once back, do not repeat it


@pytest.mark.parametrize("why", ["waiter", "draft", "busy", "blocked", "exited", "remote"])
def test_an_idle_claude_is_typed_to_only_when_it_runs_without_the_hooks(env, monkeypatch, capsys, why):
    status(env, B["opus1"], why if why == "blocked" else "working" if why == "busy" else "idle")
    if why == "waiter":
        monkeypatch.setattr(inbox, "waiter_pid", lambda run, tab: 4242)
    if why == "draft":
        (env.state / "screens" / f"{B['opus1']}.txt").write_text("output\n> half a thought\n")
    if why == "exited":  # its pane is a shell: the line would run as a command
        (env.state / "exited").write_text(B["opus1"])
    if why == "remote":
        (env.run / "agents.json").write_text(json.dumps({**ROSTER, "rex_server": "devbox"}))
        inbox.mark_read(env.run, "opus1")  # its host's hooks have made the lock
    assert team(env, "send", "opus1", "take T3") == (0 if why in ("busy", "blocked") else 3)
    assert not [c for c in calls(env) if "send" in c or "send-key" in c]
    assert [m["state"] for m in inbox.listing(env.run, "opus1")] == ["queued"]
    if why == "exited":
        assert "without this plugin's hooks, or has exited" in capsys.readouterr().out


def test_a_claude_rex_would_not_type_to_is_an_error_its_sender_repeats(env, monkeypatch):
    status(env, B["opus1"], "idle")
    refused = type("R", (), {"returncode": 1, "stdout": "", "stderr": "gone"})
    monkeypatch.setattr(ht.Rex, "type_line", lambda *a: refused)
    assert team(env, "send", "opus1", "take T3") == 1
    assert [m for m in inbox.listing(env.run, "opus1") if m["state"] == "queued"] == []  # not queued beside the repeat


def test_the_minder_types_all_a_claude_without_the_hooks_has_queued_in_one(env, monkeypatch):
    for var in ("TEAM_VERIFY_WAIT", "TEAM_PAUSE"):
        monkeypatch.setenv(var, "0")
    status(env, B["opus1"], "idle")
    (env.state / "starts").write_text(B["opus1"])
    for sender in ("agent8", "agent9"):
        inbox.post(env.run, "opus1", sender, f"[from {sender}] plan ready")
    minder.wake(env.run)
    minder.wake(env.run)
    line, enter = [c[-1] for c in typed(env)]
    file, = (env.run / "msgs").glob("*.md")
    assert str(file) in line and enter == "enter"
    assert file.read_text() == "[from agent8] plan ready\n\n[from agent9] plan ready\n"
    assert {m["state"] for m in inbox.listing(env.run, "opus1")} == {"delivered"}


def test_send_to_a_busy_claude_queues_for_its_next_step(env, capsys):
    status(env, B["opus1"], "working")
    assert team(env, "send", "opus1", "also check T4") == 0
    assert "it takes it at its next step" in capsys.readouterr().out
    assert inbox.listing(env.run, "opus1")[0]["state"] == "queued"


def test_send_to_an_idle_codex_types_the_line_into_its_block_then_enter(env, capsys):
    (env.state / "starts").write_text(B["codex1"])
    assert team(env, "send", "codex1", "take T5", "--from", "orchestrator") == 0
    assert "(typed, started)" in capsys.readouterr().out
    t = B["codex1"]
    assert typed(env) == [
        ["send", "-s", t, "-b", t, "--", "[from orchestrator] take T5"],
        ["send-key", "-s", t, "-b", t, "enter"],
    ]


def test_send_to_an_idle_codex_types_the_line(env, capsys):
    (env.state / "starts").write_text(B["codex1"])
    assert team(env, "send", "codex1", "take T5") == 0
    assert [c[-1] for c in typed(env)][-2:] == ["[from orchestrator] take T5", "enter"]
    assert inbox.listing(env.run, "codex1") == []


def test_send_types_over_the_plan_suggestion_in_an_idle_cursor_prompt(env, monkeypatch, capsys):
    block = "block:0000-cursor1"
    agents = {**ROSTER["agents"], "cursor1": {"tab_title": "cursor1", "block": block, "command": "cursor-agent"}}
    (env.run / "agents.json").write_text(json.dumps({**ROSTER, "agents": agents}))
    rule = "─" * 40
    box = f"out\n ╭{rule}╮\n │ ❯ Approved. Implement the plan.   │\n Ctrl+.:shortcuts      [unified]\n"
    (env.state / "screens" / f"{block}.txt").write_text(box)  # captured live 2026-12-30
    (env.state / "starts").write_text(block)
    monkeypatch.setenv("FAKE_REX_BUSY", "out\n ⠘⠣ Running  88 tokens\n  → Add a follow-up\n")
    assert team(env, "send", "cursor1", "approved") == 0
    assert "sent to cursor1 (typed, started)" in capsys.readouterr().out
    assert [c[-1] for c in typed(env)] == ["ctrl+u", "[from orchestrator] approved", "enter"]


def test_nothing_is_sent_into_the_callers_own_block(env, monkeypatch):
    monkeypatch.setenv("REX_BLOCK", B["codex1"])
    assert team(env, "send", "codex1", "hi") == 1
    assert typed(env) == []


@pytest.mark.parametrize("script", ["minder", "checker"])
def test_the_runs_own_scripts_reach_the_seat_they_were_started_from(env, monkeypatch, script):
    monkeypatch.setenv("REX_BLOCK", B["opus1"])
    status(env, B["opus1"], "working")
    assert team(env, "send", "opus1", "a mistake", "--from", script) == 0
    assert [m["body"] for m in inbox.claim(env.run, "opus1")] == [f"[from {script}] a mistake"]


def test_clear_types_the_harness_slash_command(env, capsys):
    status(env, B["opus1"], "idle")
    assert team(env, "clear", "opus1") == 0
    t = B["opus1"]
    assert typed(env) == [["send", "-s", t, "-b", t, "--", "/clear"], ["send-key", "-s", t, "-b", t, "enter"]]


def test_peek_prints_the_last_lines_of_the_block(env, capsys):
    (env.state / "screens" / f"{B['opus1']}.txt").write_text("a\nb\n\nc\nd\n")
    assert team(env, "peek", "opus1", "-n", "2") == 0
    assert capsys.readouterr().out == "c\nd\n"


def test_inbox_counts_each_seats_messages_by_state(env, capsys):
    inbox.post(env.run, "opus1", "orchestrator", "one")
    inbox.post(env.run, "opus1", "orchestrator", "two")
    inbox.claim(env.run, "opus1")
    inbox.post(env.run, "opus1", "orchestrator", "three")
    assert team(env, "inbox") == 0
    row = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("opus1"))
    assert row.split() == ["opus1", "1", "2", "0", "0"]


def test_a_remote_roster_sends_every_call_to_its_host(env):
    data = json.loads((env.run / "agents.json").read_text())
    data["rex_server"] = "devbox"
    (env.run / "agents.json").write_text(json.dumps(data))
    team(env, "peek", "opus1")
    assert calls(env) and all(c[:2] == ["-S", "devbox"] for c in calls(env))


@pytest.mark.parametrize("seat, message", [("opus1", "take T3"), ("codex1", "take T3\nthen T4")])
def test_a_message_another_hosts_seat_could_not_read_is_refused(env, capsys, seat, message):
    data = json.loads((env.run / "agents.json").read_text())
    data["rex_server"] = "devbox"
    (env.run / "agents.json").write_text(json.dumps(data))
    status(env, B["opus1"], "working")
    (env.state / "starts").write_text(B["codex1"])
    assert team(env, "send", seat, message) == 1
    assert "it runs on devbox" in capsys.readouterr().err
    assert not [c for c in calls(env) if "send" in c] and inbox.listing(env.run, seat) == []
    inbox.mark_read(env.run, "orchestrator")  # what a seat's own hook does, on its host
    assert team(env, "send", seat, message) == 0


def test_a_long_message_over_a_cmux_relay_is_refused(env, monkeypatch, capsys):
    data = {**ROSTER, "transport": "cmux", "ssh": "devbox"}
    data["agents"] = {k: {**v, "surface": f"surface:{k}"} for k, v in ROSTER["agents"].items()}
    (env.run / "agents.json").write_text(json.dumps(data))
    monkeypatch.delenv("CMUX_TUI_SOCKET", raising=False)
    monkeypatch.setattr(ht.Cmux, "guard", lambda self, agent: None)
    monkeypatch.setattr(ht, "check_pane", lambda *a, **k: pytest.fail("the send went on"))
    assert team(env, "send", "codex1", "take T3\nthen T4") == 1
    assert "it runs on devbox" in capsys.readouterr().err and not (env.run / "msgs").exists()


@pytest.mark.parametrize("relay, message", [(False, True), (True, False)])
def test_a_busy_codex_takes_a_cmux_message_only_without_a_relay(monkeypatch, relay, message):
    cmux, calls = ht.Cmux(relay=relay), []
    monkeypatch.setattr(cmux, "post", lambda agent, line, sender: calls.append("message") or "id1")
    monkeypatch.setattr(cmux, "inbox", lambda target: [{"id": "id1", "state": "delivered"}])
    monkeypatch.setattr(cmux, "empty_agy", lambda agent: False)
    ok = type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})
    monkeypatch.setattr(cmux, "type_line", lambda *a, **k: calls.append("typed") or ok)
    codex = ht.Agent({"tab_title": "codex1", "surface": "surface:1", "command": "codex"}, transport="cmux")
    note, problem = cmux.deliver(codex, "[from orchestrator] take T5", "busy", "orchestrator", lambda s: None)
    assert calls == ["message" if message else "typed"] and not problem


def test_discover_builds_a_rex_roster_from_seat_labelled_windows(env, tmp_path):
    def win(label, block, creator="com.superlogical.terminal"):
        return {"window_id": f"window:{label}", "label": label,
                "layers": [{"blocks": [{"block_id": block, "creator_name": creator}]}]}
    (env.state / "ls.json").write_text(json.dumps({"sessions": [{"session_id": "session:9", "label": "Mac Orchestra"}]}))
    (env.state / "inspect.json").write_text(json.dumps({"session_id": "session:9", "windows": [
        win("orchestrator", "block:o"), win("opus1", "block:a"), win("codex2", "block:c"),
        win("board", "block:b"), win("foo1", "block:f"),
    ]}))
    out = tmp_path / "roster.json"
    assert ht.main(["discover", "--rex", "Mac Orchestra", "--name", "mac-1", "--out", str(out)]) == 0
    r = json.loads(out.read_text())
    assert r["transport"] == "rex" and r["session"] == "session:9"
    assert {k: (v["block"], v["command"]) for k, v in r["agents"].items()} == {
        "orchestrator": ("block:o", "claude"), "opus1": ("block:a", "claude"), "codex2": ("block:c", "codex"),
    }


KEY_LIKE = "sk-ant-" + "a1" * 20
AGY_PROMPT = "─" * 40 + "\n>\n" + "─" * 40 + "\nesc to cancel                    auto · model\n"


def with_agy(env):
    agents = {**ROSTER["agents"], "agy1": {"tab_title": "agy1", "block": "block:0000-agy1", "command": "agy"}}
    (env.run / "agents.json").write_text(json.dumps({**ROSTER, "agents": agents}))


# every order `team send` takes its options in
ORDERS = [
    lambda r, tab, text: ["--run", r, "send", tab, text, "--from", "agent9"],
    lambda r, tab, text: ["--run", r, "send", "--from", "agent9", tab, text],
    lambda r, tab, text: ["send", tab, text, "--run", r, "--from", "agent9"],
    lambda r, tab, text: ["send", "--when-idle", tab, text, "--run", r, "--from", "agent9"],
    lambda r, tab, text: ["--run", r, "send", tab, "--from", "agent9", text, "--when-idle"],
]


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("seat", ["agy1", "codex1"])
def test_a_busy_seat_on_another_cli_gets_an_inbox_message_not_a_typed_line(env, capsys, order, seat):
    with_agy(env)
    busy = {"agy1": "⣾  Reading file...\n" + AGY_PROMPT, "codex1": CODEX_BUSY}[seat]
    (env.state / "screens" / f"block:0000-{seat}.txt").write_text(busy)
    assert ht.main(order(str(env.run), seat, f"hello {KEY_LIKE}"), sleep=lambda s: None) == 0
    out = capsys.readouterr().out
    assert typed(env) == [] and "queued: it takes it at its next tool call" in out
    [msg] = inbox.listing(env.run, seat)
    assert msg["id"][:8] in out and msg["state"] == "queued"
    assert msg["body"] == "[from agent9] hello [secret hidden]"  # the file holds no secret
    entry = json.loads((env.run / "messages.jsonl").read_text().splitlines()[-1])
    assert entry["to"] == seat and entry["text"] == "hello [secret hidden]"


PI_BOX = "out\n" + "─" * 40 + "\n{}\n" + "─" * 40 + "\n0.0%/1.0M (auto)\n"
PI_BUSY = "out\n── ⠧ Working ───\n" + PI_BOX.format("")


def pi_that(env, after):
    """A Pi seat, and a sleep that shows after(<Enters pressed so far>) on its screen once the line is typed."""
    agents = {**ROSTER["agents"], "pi1": {"tab_title": "pi1", "block": "block:0000-pi1", "command": "pi"}}
    (env.run / "agents.json").write_text(json.dumps({**ROSTER, "agents": agents}))
    screen = env.state / "screens" / "block:0000-pi1.txt"
    screen.write_text(PI_BOX.format(""))

    def sleep(_seconds):
        if typed(env):
            screen.write_text(after(sum(c[-1] == "enter" for c in typed(env))))

    return sleep


KEPT = PI_BOX.format("[from orchestrator] take T5 and read its whole\nspec first")


def test_a_line_left_in_the_box_gets_one_more_enter(env, capsys):
    sleep = pi_that(env, lambda enters: PI_BUSY if enters == 2 else KEPT)
    assert team(env, "send", "pi1", "take T5 and read its whole spec first", sleep=sleep) == 0
    assert "(typed, started)" in capsys.readouterr().out
    assert [c[-1] for c in typed(env)] == ["[from orchestrator] take T5 and read its whole spec first", "enter", "enter"]


def test_a_line_still_in_the_box_after_a_second_enter_is_reported_and_not_pressed_again(env, capsys):
    assert team(env, "send", "pi1", "take T5", sleep=pi_that(env, lambda enters: KEPT)) == ht.UNSEEN
    assert "still looks idle" in capsys.readouterr().out
    assert [c[-1] for c in typed(env)].count("enter") == 2


@pytest.mark.parametrize("why", ["empty", "busy", "blocked", "a person's text", "a menu"])
def test_no_second_enter_unless_the_seat_is_idle_with_our_line_in_its_box(env, why):
    shown = {"empty": PI_BOX.format(""), "busy": PI_BUSY.replace("out", "[from orchestrator] x"), "blocked": KEPT,
             "a person's text": PI_BOX.format("half a thought"), "a menu": PI_BOX.format("› 1. Yes, run it")}[why]  # fmt: skip

    def after(_enters):
        if why == "blocked":
            status(env, "block:0000-pi1", "blocked")
        return shown

    team(env, "send", "pi1", "take T5", sleep=pi_that(env, after))
    assert [c[-1] for c in typed(env)] == ["[from orchestrator] take T5", "enter"]


def test_a_codex_that_asks_to_approve_a_command_gets_no_second_enter(env):
    screen = env.state / "screens" / f"{B['codex1']}.txt"

    def asks(_seconds):  # its screen reads idle while the prompt is open, and Enter would say yes
        if typed(env):
            screen.write_text("› [from orchestrator] take T5\n\n  Would you like to run rm -rf build?\n› 1. Yes, proceed (y)\n  2. No\n")

    team(env, "send", "codex1", "take T5", sleep=asks)
    assert [c[-1] for c in typed(env)] == ["[from orchestrator] take T5", "enter"]


LONG = "`cp {list,form}.tsx <repo>/stage/web/src/` ended, exit 1, with uncommitted edits: read its log, fix it and run it again. At its menu pick 1. Yes, proceed this time (y)"


@pytest.mark.parametrize("row, enters", [
    ("ended, exit 1, with uncommitted edits: read its     ↑", 2),  # Codex scrolled our first row out of its box
    ("wait, do not touch the uncommitted edits yet", 1),  # a person's text
    ("1. Yes, proceed this time (y)", 1),  # an open menu, whose row our line quotes
    ("fix it and run it     ↑", 1),  # ours, but too short to tell from a person's text
])  # fmt: skip
def test_a_scrolled_codex_box_gets_one_more_enter_only_on_our_line(env, row, enters):
    screen = env.state / "screens" / f"{B['codex1']}.txt"

    def scrolled(_seconds):
        if typed(env):
            screen.write_text(f"out\n› {row}\n  log\n")

    team(env, "send", "codex1", LONG, sleep=scrolled)
    assert [c[-1] for c in typed(env)] == [f"[from orchestrator] {LONG}", *["enter"] * enters]


@pytest.mark.parametrize("argv, sender", [
    (["--run", "R", "--seat", "agent9", "send", "codex1", "hi"], "agent9"),
    (["--run", "R", "send", "--seat", "agent9", "codex1", "hi"], "agent9"),
    (["send", "codex1", "hi", "--seat", "agent9", "--run", "R"], "agent9"),
    (["--seat", "agent9", "send", "codex1", "hi", "--from", "agent8", "--run", "R"], "agent8"),
    (["--run", "R", "send", "--from", "agent8", "codex1", "hi", "--seat", "agent9"], "agent8"),
    (["--run", "R", "send", "codex1", "hi", "--seat", KEY_LIKE], "[secret hidden]"),
    (["--run", "R", "--seat", KEY_LIKE, "send", "codex1", "hi"], "[secret hidden]"),
    (["--run", "R", "send", "codex1", "hi", "--from", KEY_LIKE], "[secret hidden]"),
])  # fmt: skip
def test_seat_names_the_sender_in_every_option_order(env, monkeypatch, argv, sender):
    monkeypatch.setenv("TEAM_SEAT", "opus1")  # the seat the command runs in, which --seat goes before
    ht.main([str(env.run) if a == "R" else a for a in argv], sleep=lambda s: None)
    assert typed(env)[0][-1] == f"[from {sender}] hi"
    assert KEY_LIKE not in (env.run / "messages.jsonl").read_text()


@pytest.mark.parametrize("argv", [["--seat", "agent9", "log", "agent8", "done", "x"], ["log", "agent8", "done", "x", "--seat", "agent9"]])
def test_seat_changes_nothing_on_another_verb(env, argv):
    (env.run / "logbook.md").write_text("| when | who | event | detail |\n|---|---|---|---|\n")
    assert team(env, *argv) == 0
    row = (env.run / "logbook.md").read_text()
    assert "agent8" in row and "agent9" not in row


def test_a_seat_that_goes_idle_before_its_hooks_take_the_message_gets_it_typed(env, capsys):
    screen = env.state / "screens" / f"{B['codex1']}.txt"
    screen.write_text(CODEX_BUSY)
    (env.state / "starts").write_text(B["codex1"])

    def gone_idle(_: float) -> None:  # its last Stop ran before the post
        if not typed(env):
            screen.write_text(IDLE)

    assert team(env, "send", "codex1", "take T5", "--from", "agent9", sleep=gone_idle) == 0
    assert [c[-1] for c in typed(env)][-2:] == ["[from agent9] take T5", "enter"]
    assert "(typed, started)" in capsys.readouterr().out
    [msg] = inbox.listing(env.run, "codex1")
    assert msg["state"] == "delivered"  # its hooks will not hand it over a second time


def test_over_a_remote_rex_only_the_seats_own_lock_shows_its_hooks_read_this_inbox(tmp_path):
    codex = ht.Agent({"tab_title": "codex1", "block": "block:1", "command": "codex"}, transport="rex")
    rex, inbox_dir = ht.Rex("tcp://remote:1"), tmp_path / "inbox"
    inbox_dir.mkdir()
    (inbox_dir / "opus1.lock").touch()  # another seat's hooks, or an earlier local post to it
    assert not rex.takes(codex, tmp_path)
    (inbox_dir / "codex1.lock").touch()
    assert rex.takes(codex, tmp_path)


def test_a_message_whose_typed_fallback_fails_is_queued_again(env, monkeypatch):
    screen = env.state / "screens" / f"{B['codex1']}.txt"
    screen.write_text(CODEX_BUSY)

    def refused(self, target, text, sleep):
        raise ht.TeamError(f"rex send-key enter failed for {target}")

    monkeypatch.setattr(ht.Rex, "type_line", refused)
    assert team(env, "send", "codex1", "take T5", "--from", "agent9", sleep=lambda _: screen.write_text(IDLE)) != 0
    assert [m["state"] for m in inbox.listing(env.run, "codex1")] == ["queued"]  # its hooks or the minder hand it over
    monkeypatch.setattr(ht, "empty_input", lambda term, agent: refused(None, agent.target, "", None))  # the clear before it
    screen.write_text(CODEX_BUSY)
    assert team(env, "send", "codex1", "take T6", "--from", "agent9", sleep=lambda _: screen.write_text(IDLE)) != 0
    assert [m["state"] for m in inbox.listing(env.run, "codex1")] == ["queued", "queued"]


def test_a_busy_seat_with_a_draft_still_gets_an_inbox_message(env, capsys):
    with_agy(env)
    busy = AGY_PROMPT.replace("\n>\n", "\n> half a thought\n")
    (env.state / "screens" / "block:0000-agy1.txt").write_text("⣾  Reading file...\n" + busy)
    assert team(env, "send", "agy1", "stop", "--from", "agent9", sleep=lambda _: None) == 0
    assert typed(env) == [] and "queued: it takes it at its next tool call" in capsys.readouterr().out
    assert [m["state"] for m in inbox.listing(env.run, "agy1")] == ["queued"]
    assert not (env.run / ht.WHEN_IDLE).exists()  # not held for the draft to clear


def test_a_seat_that_went_idle_with_a_draft_keeps_the_message_queued(env, capsys):
    with_agy(env)
    screen = env.state / "screens" / "block:0000-agy1.txt"
    screen.write_text("⣾  Reading file...\n" + AGY_PROMPT)
    drafting = AGY_PROMPT.replace("\n>\n", "\n> half a thought\n")
    assert team(env, "send", "agy1", "take T5", "--from", "agent9", sleep=lambda _: screen.write_text(drafting)) == 0
    assert typed(env) == [] and "queued: it takes it at its next tool call" in capsys.readouterr().out
    assert [m["state"] for m in inbox.listing(env.run, "agy1")] == ["queued"]


def test_the_minder_types_a_message_still_queued_for_an_idle_seat_once(env, monkeypatch):
    for var in ("TEAM_VERIFY_WAIT", "TEAM_PAUSE"):
        monkeypatch.setenv(var, "0")
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(IDLE)
    (env.state / "starts").write_text(B["codex1"])
    mid = inbox.post(env.run, "codex1", "agent9", "[from agent9] take T5")  # an inbox.py post, or a send that raced a Stop
    minder.wake(env.run)
    minder.wake(env.run)
    assert [c[-1] for c in typed(env)] == ["[from agent9] take T5", "enter"]
    assert inbox.state_of(env.run, "codex1", mid)["state"] == "delivered"


def test_the_minder_leaves_a_busy_or_drafting_seat_to_its_hooks(env):
    with_agy(env)
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(CODEX_BUSY)
    (env.state / "screens" / "block:0000-agy1.txt").write_text(AGY_PROMPT.replace("\n>\n", "\n> half a thought\n"))
    for seat in ("codex1", "agy1"):
        inbox.post(env.run, seat, "agent9", "take T5")
    minder.wake(env.run)
    assert typed(env) == []
    assert {m["state"] for s in ("codex1", "agy1") for m in inbox.listing(env.run, s)} == {"queued"}


# what an Antigravity seat showed on a run whose proxy had lost its sign-in (2026-12-15), over its input box
FAILED = "API error (attempt 8): Error 503 Service Unavailable: auth_unavailable: no auth available"
DOWN = f"earlier output\n{FAILED}\n" + AGY_PROMPT


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(minder, "send", lambda run, seat, text, by="minder": out.append((seat, text)) or True)
    return out


def downs(env):
    return [(e["op"], e["for_seat"], e["text"]) for e in board.read_events(env.run)[0] if e["op"] in ("down", "up")]


@pytest.fixture
def agy(env):
    with_agy(env)


def agy_screen(env, text):
    (env.state / "screens" / "block:0000-agy1.txt").write_text(text)


def test_the_minder_records_a_seat_whose_model_keeps_failing_once_and_names_it_to_the_orchestrator(env, agy, sent):
    agy_screen(env, DOWN)
    minder.down(env.run)
    minder.down(env.run)
    assert downs(env) == [("down", "agy1", "agy1's model keeps failing: " + FAILED)]
    [(to, text)] = sent
    assert to == "orchestrator" and "agy1's CLI ends on a model error" in text and "board reassign" in text


def test_a_grok_seat_whose_turn_ends_on_a_model_error_inside_its_boxed_prompt_is_down(env, sent):
    agents = {**ROSTER["agents"], "grok1": {"tab_title": "grok1", "block": "block:0000-grok1", "command": "grok"}}
    (env.run / "agents.json").write_text(json.dumps({**ROSTER, "agents": agents}))
    rule = "─" * 40  # grok's prompt box, as captured live
    box = f"  ╭{rule}╮\n  │ ❯     │\n  ╰{rule} Grok 4.7 (high) · always-approve ─╯\n"
    (env.state / "screens" / "block:0000-grok1.txt").write_text(f"{FAILED}\n{box}")
    minder.down(env.run)
    assert downs(env) == [("down", "grok1", "grok1's model keeps failing: " + FAILED)]


def test_the_minder_leaves_a_busy_seat_with_a_model_error_on_screen(env, sent):
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(FAILED + "\n" + CODEX_BUSY)  # it is trying again
    minder.down(env.run)
    assert downs(env) == [] and sent == []


def test_the_minder_records_a_seat_whose_model_answers_again(env, agy, sent):
    agy_screen(env, DOWN)
    minder.down(env.run)
    agy_screen(env, "fine\n" + AGY_PROMPT)
    minder.down(env.run)
    minder.down(env.run)
    assert [(op, seat) for op, seat, _ in downs(env)] == [("down", "agy1"), ("up", "agy1")]


def test_a_short_answer_after_the_error_is_a_seat_that_answers_again(env, agy, sent):
    agy_screen(env, DOWN)
    minder.down(env.run)
    agy_screen(env, f"{FAILED}\n> go on\ndone\n" + AGY_PROMPT)  # the error is still on screen, above its next turn
    minder.down(env.run)
    assert [(op, seat) for op, seat, _ in downs(env)] == [("down", "agy1"), ("up", "agy1")]


def test_a_seat_whose_answer_mentions_an_api_error_is_not_down(env, agy, sent):
    agy_screen(env, "Fixed the API error handling; Error 503 now retries. All tests pass.\n" + AGY_PROMPT)
    minder.down(env.run)
    assert downs(env) == [] and sent == []


def test_a_seat_the_orchestrator_was_not_told_of_is_told_at_the_next_pass(env, agy, monkeypatch):
    went = iter([False, True])
    tries = []
    monkeypatch.setattr(minder, "send", lambda run, seat, text, by="minder": tries.append(seat) or next(went))
    agy_screen(env, DOWN)
    minder.down(env.run)  # the orchestrator's prompt was open, so team send refused it
    assert downs(env) == []
    minder.down(env.run)
    assert tries == ["orchestrator", "orchestrator"] and [op for op, *_ in downs(env)] == ["down"]


def test_a_screen_that_cannot_be_read_is_no_answer(env, agy, sent, monkeypatch):
    agy_screen(env, DOWN)
    minder.down(env.run)
    monkeypatch.setattr(ht, "pane_state", lambda term, agent: "idle")
    monkeypatch.setattr(ht.Rex, "capture", lambda self, target, lines: None)
    minder.down(env.run)
    assert [op for op, *_ in downs(env)] == ["down"]


def test_a_down_seat_of_an_earlier_run_does_not_hide_this_runs(env, agy, sent, monkeypatch):
    old = board.event("minder", "down", board.NO_TICKET, text="agy1's model keeps failing: old", for_seat="agy1")
    board.change(env.run, lambda _: [{**old, "run_id": "run-1"}])
    monkeypatch.setattr(store.FileStore, "run_id", "run-2")  # as a team's Postgres reads back every run's events
    agy_screen(env, DOWN)
    minder.down(env.run)
    assert sent and [op for op, seat, _ in downs(env) if seat == "agy1"] == ["down", "down"]


def test_the_orchestrators_failing_model_is_recorded_and_not_sent_to_itself(env, sent):
    (env.state / "screens" / f"{B['orch']}.txt").write_text(f"{FAILED}\n> \n  ? for shortcuts\n")
    minder.down(env.run)
    assert [(op, seat) for op, seat, _ in downs(env)] == [("down", "orchestrator")]
    assert sent == []


def test_a_secret_on_a_failing_seats_screen_is_hidden_on_the_board_and_in_the_message(env, agy, sent):
    agy_screen(env, f"API error: Error 502 key {KEY_LIKE}\n" + AGY_PROMPT)
    minder.down(env.run)
    [(_, _, text)] = downs(env)
    [(_, said)] = sent
    assert KEY_LIKE not in text + said and "[secret hidden]" in text and "[secret hidden]" in said


def test_the_minder_reads_failing_models_before_it_wakes_any_seat(env, monkeypatch):
    did = []
    for step in ("down", "tell", "deliver", "wake", "nag"):
        monkeypatch.setattr(minder, step, lambda run, *a, step=step, **kw: did.append(step))
    monkeypatch.setattr(minder, "named", lambda run: {"free": [], "idle": [], "quiet": [], "late": []})
    monkeypatch.setattr(minder, "NAG", 0)
    monkeypatch.setattr(minder.board, "live_reading", lambda run: (None, False))
    assert minder.main(["--run", str(env.run), "--once"]) == 0
    assert did == ["down", "tell", "deliver", "wake", "nag"]


@pytest.mark.parametrize("order", ORDERS)
def test_an_idle_agy_seat_is_still_typed_to(env, monkeypatch, order):
    with_agy(env)
    monkeypatch.setenv("FAKE_REX_BUSY", "⣾  Reading file...\n" + AGY_PROMPT)
    (env.state / "screens" / "block:0000-agy1.txt").write_text(AGY_PROMPT)
    (env.state / "starts").write_text("block:0000-agy1")
    assert ht.main(order(str(env.run), "agy1", f"hello {KEY_LIKE}"), sleep=lambda s: None) == 0
    assert [c[-1] for c in typed(env)][-2:] == ["[from agent9] hello [secret hidden]", "enter"]
    assert inbox.listing(env.run, "agy1") == []


@pytest.mark.parametrize("order", [o for o in ORDERS if "--when-idle" in o("r", "t", "x")])
def test_a_blocked_agy_pane_is_held_with_when_idle_not_posted(env, capsys, order):
    with_agy(env)
    (env.state / "screens" / "block:0000-agy1.txt").write_text(AGY_PROMPT)
    status(env, "block:0000-agy1", "blocked")
    assert ht.main(order(str(env.run), "agy1", f"hello {KEY_LIKE}"), sleep=lambda s: None) == 0
    held, = (env.run / ht.WHEN_IDLE / "agy1").glob("*.json")
    assert json.loads(held.read_text())["text"] == "hello [secret hidden]"
    assert "held for agy1, blocked" in capsys.readouterr().out
    assert typed(env) == [] and inbox.listing(env.run, "agy1") == []


# ---------------------------------------------------------------------------------- send --log


@pytest.mark.parametrize("order", ORDERS)
def test_claude_receives_masked_disk_warning_from_minder(env, order, monkeypatch, capsys):
    status(env, B["orch"], "working")
    argv = order(str(env.run), "orchestrator", "-")
    argv[argv.index("agent9")] = "minder"
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"Low disk space {KEY_LIKE}\n"))
    assert ht.main(argv, sleep=lambda s: None) == 0
    msg, = inbox.listing(env.run, "orchestrator")
    assert msg["body"] == "[from minder] Low disk space [secret hidden]"
    assert json.loads((env.run / "messages.jsonl").read_text())["text"] == "Low disk space [secret hidden]"
    monkeypatch.setenv("TEST_TOKEN", KEY_LIKE + "\x1b")
    monkeypatch.setattr(sys, "stdin", io.StringIO(KEY_LIKE + "\x1b"))
    assert ht.main(argv) != 0
    assert "control character" in capsys.readouterr().err
    assert len(inbox.listing(env.run, "orchestrator")) == 1


def test_send_log_sends_and_logs_under_the_senders_name(env, capsys):
    (env.run / "logbook.md").write_text("")
    status(env, B["orch"], "working")
    long = "and the diff " * 40
    argv = ("send", "orchestrator", f"plan ready\nT1 {long}{KEY_LIKE}", "--from", "opus1", "--log", "plan sent")
    assert team(env, *argv, "--pr", "7") == 0
    assert len(inbox.claim(env.run, "orchestrator")) == 1
    file, = (env.run / "msgs").glob("*.md")
    assert file.read_text() == f"plan ready\nT1 {long}[secret hidden]\n"
    assert (env.run / "logbook.md").read_text().endswith(
        f"| opus1 · PR 7 | plan sent | plan ready T1 {long}[secret hidden] |\n"
    )


@pytest.mark.parametrize(
    "event,why",
    [("plan sent", "refused"), ("done", "no logbook"), ("done", "read only")],
)
def test_send_log_does_both_or_neither(env, capsys, event, why):
    if why != "no logbook":
        (env.run / "logbook.md").write_text("")
    if why == "read only":
        (env.run / "logbook.md").chmod(0o444)
    if why == "refused":
        (env.state / "missing").write_text(B["opus1"])
    assert team(env, "send", "opus1", "hi", "--log", event) != 0
    assert inbox.claim(env.run, "opus1") == []
    if why == "refused":
        assert (env.run / "logbook.md").read_text() == ""


@pytest.mark.parametrize("label", ["0.4 merged", "merged, clean up", "build on 0.5 head"])
@pytest.mark.parametrize("last", [True, False])
def test_a_log_label_may_hold_digits_dots_and_commas(env, label, last):
    (env.run / "logbook.md").write_text("")
    status(env, B["orch"], "working")
    log = ("--log", label)
    assert team(env, "send", *(() if last else log), "orchestrator", "slice is in", "--from", "opus1", *(log if last else ())) == 0
    (message,) = inbox.claim(env.run, "orchestrator")
    assert message["body"] == "[from opus1] slice is in"
    assert (env.run / "logbook.md").read_text().endswith(f"| opus1 | {label} | slice is in |\n")


# every place `send` takes --log and --seat in: before the seat, between it and the text, and last
LOG_ORDERS = [
    lambda log, seat: [*seat, "send", *log, "orchestrator", "slice is in"],
    lambda log, seat: [*seat, "send", "orchestrator", *log, "slice is in"],
    lambda log, seat: [*seat, "send", "orchestrator", "slice is in", *log],
    lambda log, seat: ["send", *seat, *log, "orchestrator", "slice is in"],
    lambda log, seat: ["send", "orchestrator", *log, *seat, "slice is in"],
    lambda log, seat: ["send", "orchestrator", "slice is in", *log, *seat],
]
FITTED = [
    ("done; rm", "done rm"),
    ("a | b", "a b"),
    ("R2: threads answered", "R2 threads answered"),
    ("[T4] pushed (again)", "T4 pushed again"),
    ("rebased onto main, suite green and pushed again", "rebased onto main, suite green and pushed"),
]


@pytest.mark.parametrize("order", LOG_ORDERS)
@pytest.mark.parametrize("label, fitted", FITTED)
def test_a_log_label_is_fitted_and_the_message_still_goes(env, capsys, order, label, fitted):
    (env.run / "logbook.md").write_text("")
    status(env, B["orch"], "working")
    assert team(env, *order(("--log", label), ("--seat", "opus1"))) == 0
    (message,) = inbox.claim(env.run, "orchestrator")
    assert message["body"] == "[from opus1] slice is in"
    (row,) = (env.run / "logbook.md").read_text().splitlines()
    assert row.endswith(f"| opus1 | {fitted} | slice is in |")
    assert f"logged as: {fitted}\n" in capsys.readouterr().out


@pytest.mark.parametrize("label, fitted", FITTED)
@pytest.mark.parametrize("seat", [("--seat", "agent9"), ()])
@pytest.mark.parametrize("first", [True, False])
def test_team_log_fits_its_label_too(env, capsys, label, fitted, seat, first):
    (env.run / "logbook.md").write_text("")
    row = ("opus1", label, "slice is in")
    assert team(env, *((*seat, "log", *row) if first else ("log", *row, *seat))) == 0
    (kept,) = (env.run / "logbook.md").read_text().splitlines()
    assert kept.endswith(f"| opus1 | {fitted} | slice is in |") and kept in capsys.readouterr().out


@pytest.mark.parametrize("label", ["", "  ", ";;", "plan\nsent", "a: b\nc", "done;\x1b[2J", "x" * 42])
def test_a_log_label_with_nothing_to_fit_still_stops_the_message(env, label):
    (env.run / "logbook.md").write_text("")
    status(env, B["orch"], "working")
    assert team(env, "send", "orchestrator", "hi", "--from", "opus1", "--log", label) != 0
    assert team(env, "log", "opus1", label, "hi") != 0
    assert inbox.claim(env.run, "orchestrator") == [] and (env.run / "logbook.md").read_text() == ""


@pytest.mark.parametrize("lead, fitted", [
    ("rebased, pushed and answered: key=", "rebased, pushed and answered key [secret hidden]"),  # kept whole
    ("rebased, pushed, suite green; now with ", "rebased, pushed, suite green now with"),  # past the cut, dropped whole
])  # fmt: skip
def test_a_secret_a_cut_label_would_split_leaves_no_part_of_it(env, monkeypatch, lead, fitted):
    (env.run / "logbook.md").write_text("")
    status(env, B["orch"], "working")
    secret = "1.secret.value.12345"
    monkeypatch.setenv("TEST_TOKEN", secret)
    label = f"{lead}{secret} today"
    assert team(env, "send", "orchestrator", "hi", "--from", "opus1", "--log", label) == 0
    assert team(env, "log", "opus1", label, "hi") == 0
    rows = (env.run / "logbook.md").read_text()
    assert rows.count(f"| {fitted} | hi |") == 2 and "1.s" not in rows and "12345" not in rows


def test_a_secret_in_a_log_label_is_hidden(env, monkeypatch):
    (env.run / "logbook.md").write_text("")
    status(env, B["orch"], "working")
    monkeypatch.setenv("TEST_TOKEN", "1.secret.value.12345")
    assert team(env, "send", "orchestrator", "hi", "--from", "opus1", "--log", "used 1.secret.value.12345") == 0
    assert team(env, "log", "opus1", "1.secret.value.12345", "got 1.secret.value.12345") == 0
    rows = (env.run / "logbook.md").read_text()
    assert team(env, "send", "orchestrator", "again", "--log", "used [secret hidden]") == 0  # as the minder sends a held one
    assert "1.secret" not in rows and "| used [secret hidden] | hi |" in rows and "| [secret hidden] | got [secret hidden] |" in rows


# -------------------------------------------------------------------------------------- assign


@pytest.fixture
def ticket(env, monkeypatch):
    """T1, open, on the run's board."""
    monkeypatch.setenv("BOARD_LIVE", "0")
    import board

    assert board.main(["--run", str(env.run), "--seat", "orchestrator", "add", "fix the page"]) == 0
    return lambda *argv: board.main(["--run", str(env.run), *argv])


@pytest.mark.parametrize("argv, sender", [
    (["--seat", "agent9", "assign", "opus1", "T1"], "agent9"),
    (["assign", "--seat", "agent9", "opus1", "T1"], "agent9"),
    (["assign", "opus1", "T1", "--seat", "agent9"], "agent9"),
    (["assign", "opus1", "T1", "--seat", "agent9", "--from", "agent8"], "agent8"),
    (["assign", "opus1", "T1", "--seat", KEY_LIKE], "[secret hidden]"),
])  # fmt: skip
def test_assign_takes_its_sender_from_seat_in_every_option_order(env, ticket, argv, sender):
    status(env, B["opus1"], "idle")
    took = []
    assert team(env, *argv, sleep=lambda _: took.extend(inbox.claim(env.run, "opus1"))) == 0
    assert took[0]["body"].startswith(f"[from {sender}] ")
    assert KEY_LIKE not in (env.run / "messages.jsonl").read_text()
    (gave,) = assigns(env)
    assert (gave["by"], gave["id"], gave["to"], gave["text"]) == (sender, "T1", "opus1", "to opus1")
    assert KEY_LIKE not in (env.run / "tickets.jsonl").read_text()


def assigns(env) -> list[dict]:
    """The assignments on the run's board."""
    return [e for e in board.read_events(env.run)[0] if e["op"] == "assign"]


def test_assign_is_on_the_board_before_the_seat_is_cleared(env, ticket, monkeypatch):
    status(env, B["opus1"], "idle")
    clear, seen = ht.cmd_clear, []

    def cleared(*a):
        seen.append((typed(env), [e["to"] for e in assigns(env)]))
        return clear(*a)

    monkeypatch.setattr(ht, "cmd_clear", cleared)
    assert team(env, "assign", "opus1", "T1", sleep=lambda _: inbox.claim(env.run, "opus1")) == 0
    assert seen == [([], ["opus1"])]
    assert ticket("--seat", "opus1", "take", "T1") == 0  # the seat's own take works as before


def test_assign_stops_when_another_seat_takes_the_ticket_as_it_checks(env, capsys, ticket, monkeypatch):
    status(env, B["opus1"], "idle")
    check = board.before_take

    def taken_meanwhile(run, seat, t, *a, **kw):
        check(run, seat, t, *a, **kw)
        if seat == "opus1":
            assert ticket("--seat", "codex1", "take", "T1") == 0

    monkeypatch.setattr(board, "before_take", taken_meanwhile)
    assert team(env, "assign", "opus1", "T1") == 1
    assert "T1 is taken by codex1" in capsys.readouterr().err
    assert assigns(env) == [] and typed(env) == []


def test_assign_gives_another_seat_the_ticket_of_one_too_busy_to_clear(env, ticket):
    status(env, B["opus1"], "working")
    status(env, B["codex1"], "idle")
    assert team(env, "assign", "opus1", "T1") == 1
    assert team(env, "assign", "codex1", "T1", sleep=lambda _: inbox.claim(env.run, "codex1")) in (0, ht.UNSEEN)
    assert ticket("--seat", "codex1", "take", "T1") == 0


def test_two_assigns_in_a_row_work_when_the_first_carries_a_pr_that_needs_work(env, capsys, ticket, monkeypatch):
    chief = ("--seat", "orchestrator")
    assert ticket("note", "T1", "its PR", "--pr", "7", *chief) == 0 and ticket("add", "new work", *chief) == 0
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "2 open review threads" if t["pr"] else None)
    monkeypatch.setenv("GH_REPO", "o/r")  # T1 has no worktree to read its repo from
    for seat in ("opus1", "codex1"):
        status(env, B[seat], "idle")
    take = lambda seat: lambda _: inbox.claim(env.run, seat)  # noqa: E731
    assert team(env, "assign", "codex1", "T2", sleep=take("codex1")) == 1  # nobody is on PR 7
    assert "nobody is on these" in capsys.readouterr().err and assigns(env) == []
    assert team(env, "assign", "opus1", "T1", sleep=take("opus1")) == 0
    assert team(env, "assign", "codex1", "T2", sleep=take("codex1")) in (0, ht.UNSEEN), capsys.readouterr().err
    assert [(e["id"], e["to"]) for e in assigns(env)] == [("T1", "opus1"), ("T2", "codex1")]


def test_assign_records_no_sender_with_a_control_character(env, ticket):
    status(env, B["opus1"], "idle")
    assert team(env, "assign", "opus1", "T1", "--from", "a\x1bb") == 2
    assert assigns(env) == [] and typed(env) == []


def test_assign_clears_the_seat_and_sends_one_message_with_all_it_needs(env, capsys, ticket):
    status(env, B["opus1"], "idle")
    took = []
    capsys.readouterr()
    assert team(env, "assign", "opus1", "T1", sleep=lambda _: took.extend(inbox.claim(env.run, "opus1"))) == 0
    assert capsys.readouterr().out.startswith("T1: no class, rung any; opus1 is on no listed rung\n")
    b = B["opus1"]
    assert typed(env)[0] == ["send", "-s", b, "-b", b, "--", "/clear"]
    (message,) = took
    text = message["body"]
    if "msgs/" in text:  # a line over MAX_LINE goes to a file
        (file,) = (env.run / "msgs").iterdir()
        text = file.read_text()
    assert str(SCRIPTS.parent / "skills") in text and "everyone/seat-basics" in text and "builder/review-findings" in text
    assert "Read each file by its own path" in text and "cat <path>" in text and "loop over names is not counted" in text
    for part in ("T1: fix the page", "orchestrator is asking", str(env.run.resolve() / "brief.md"),
                 "with your file-read tool, or in `sed -n` parts: one `cat` of it is cut short",
                 "In a team run, these win", "`board take T1`", "builder/review-findings"):  # fmt: skip
        assert part in text


def test_assign_names_the_tickets_scratch_in_the_board_ids_case(env, capsys, ticket):
    status(env, B["opus1"], "idle")
    took = []
    assert team(env, "assign", "opus1", "T1", sleep=lambda _: took.extend(inbox.claim(env.run, "opus1"))) == 0
    (message,) = took
    text = message["body"]
    if "msgs/" in text:
        (file,) = (env.run / "msgs").iterdir()
        text = file.read_text()
    assert "Your scratch is $HOME/.cache/T1 (this exact case)." in text
    assert holds.HOW_A_READ_COUNTS in text  # a loop over skill files is not a counted read


def test_assign_sends_nothing_when_the_seat_may_not_take_it_or_is_busy(env, capsys, ticket):
    ticket("--seat", "codex1", "take", "T1")
    assert team(env, "assign", "opus1", "T1") == 1
    assert "T1 is taken by codex1" in capsys.readouterr().err
    assert assigns(env) == []
    assert team(env, "assign", "opus1", "T9") != 0
    ticket("--seat", "codex1", "drop", "T1", "stuck")
    status(env, B["opus1"], "working")
    assert team(env, "assign", "opus1", "T1") == 1
    assert typed(env) == [] and inbox.claim(env.run, "opus1") == []


def test_assign_delivers_a_ticket_reassigned_to_the_seat_with_no_take(env, capsys, ticket):
    assert ticket("--seat", "orchestrator", "reassign", "T1", "opus1", "codex1 is stuck") == 0
    status(env, B["opus1"], "idle")
    took = []
    assert team(env, "assign", "opus1", "T1", sleep=lambda _: took.extend(inbox.claim(env.run, "opus1"))) == 0
    (message,) = took
    text = message["body"]
    if "msgs/" in text:
        (file,) = (env.run / "msgs").iterdir()
        text = file.read_text()
    assert str(SCRIPTS.parent / "skills") in text and "everyone/seat-basics" in text and "builder/review-findings" in text
    assert "Read each file by its own path" in text and "cat <path>" in text and "loop over names is not counted" in text
    assert "already yours (reassigned)" in text and "`board show T1`" in text
    assert assigns(env) == []  # the reassign is on the board already
    assert "board take" not in text


def test_assign_holds_back_a_reassigned_ticket_while_the_seats_own_pr_needs_work(env, capsys, ticket, monkeypatch):
    import board

    assert ticket("--seat", "orchestrator", "reassign", "T1", "opus1", "codex1 is stuck") == 0
    status(env, B["opus1"], "idle")

    def own_pr_first(run, seat, t, hold=True):
        raise board.Refused("PR 9 (T9) is opus1's and has a failed check: finish it before another ticket")

    monkeypatch.setattr(board, "before_take", own_pr_first)
    assert team(env, "assign", "opus1", "T1") == 1
    assert "finish it before another ticket" in capsys.readouterr().err
    assert typed(env) == [] and inbox.claim(env.run, "opus1") == []


@pytest.mark.parametrize("argv", [
    ("--seat", "orchestrator", "assign", "opus1", "T2"),
    ("assign", "opus1", "T2", "--seat", "orchestrator"),
    ("assign", "--seat", "orchestrator", "opus1", "T2"),
])
def test_assign_refusal_on_own_pr_records_no_hold_in_every_option_order(env, capsys, ticket, monkeypatch, argv):
    assert ticket("--seat", "opus1", "take", "T1") == 0
    assert ticket("--seat", "opus1", "put", "T1", "--pr", "7") == 0
    assert ticket("--seat", "orchestrator", "add", "next task") == 0
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "1 open review thread" if t["pr"] == 7 else None)
    monkeypatch.setenv("GH_REPO", "o/r")
    status(env, B["opus1"], "idle")
    capsys.readouterr()
    assert team(env, *argv) == 1
    assert "PR 7 (T1) is opus1's and has 1 open review thread: finish it before another ticket" in capsys.readouterr().err
    assert [e for e in board.read_events(env.run)[0] if e["op"] == "hold"] == []
    msgs = (env.run / "messages.jsonl").read_text() if (env.run / "messages.jsonl").exists() else ""
    assert "is held" not in msgs
    assert assigns(env) == [] and typed(env) == [] and inbox.claim(env.run, "opus1") == []


def test_assign_still_refuses_a_ticket_the_seat_took_itself(env, capsys, ticket):
    ticket("--seat", "opus1", "take", "T1")
    status(env, B["opus1"], "idle")
    assert team(env, "assign", "opus1", "T1") == 1
    assert typed(env) == [] and inbox.claim(env.run, "opus1") == []


def test_masked_message_that_grows_past_inline_limit_uses_file(env):
    status(env, B["orch"], "working")
    message = "https://sam:x@example.invalid/".ljust(ht.MAX_LINE, "a")
    assert team(env, "send", "orchestrator", message, "--from", "opus1") == 0
    msg, = inbox.listing(env.run, "orchestrator")
    file, = (env.run / "msgs").glob("*.md")
    assert str(file) in msg["body"]
    assert file.read_text() == message.replace(":x@", ":[secret hidden]@") + "\n"


@pytest.mark.parametrize("assigned", [False, True])
def test_assignment_explains_direct_reads_and_masks_secrets(env, ticket, monkeypatch, assigned):
    chief = ("--seat", "orchestrator")
    assert ticket("note", "T1", "new query", "--class", "database", *chief) == 0
    if assigned:
        assert ticket("reassign", "T1", "opus1", "query", *chief) == 0
    monkeypatch.setenv("EXAMPLE_TOKEN", "orchestrator is asking")
    monkeypatch.setattr(ht, "MAX_LINE", 100 if assigned else 2000)
    status(env, B["opus1"], "idle")
    took = []
    assert team(env, "assign", "opus1", "T1", sleep=lambda _: took.extend(inbox.claim(env.run, "opus1"))) == 0
    text = took[0]["body"]
    assert ("msgs/" in text) == assigned
    if assigned:
        text = next((env.run / "msgs").iterdir()).read_text()
    assert "builder/database-work/SKILL.md" in text and "cat <path>" in text and "loop over names" in text
    assert "[secret hidden]" in text and "orchestrator is asking" not in text


def test_cooldown_blocks_minder_wake_and_team_send_until_expiry(env, monkeypatch, capsys):
    from datetime import UTC, datetime, timedelta

    monkeypatch.setenv("TEAM_VERIFY_WAIT", "0.01")
    monkeypatch.setenv("TEAM_PAUSE", "0")
    now = datetime.now(UTC)
    future = (now + timedelta(seconds=120)).isoformat(timespec="seconds")
    locks = env.run / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    # opus1 has no waiter (simulating a >86,400s cooldown after inbox.py wait timed out);
    # codex1 is a TAKES seat. Both are idle and have future StopFailure cooldown markers.
    status(env, B["opus1"], "idle")
    status(env, B["codex1"], "idle")
    (locks / "down-opus1.json").write_text(json.dumps({"seat": "opus1", "error": "rate_limit", "until": future}))
    (locks / "down-codex1.json").write_text(json.dumps({"seat": "codex1", "error": "rate_limit", "until": future}))

    m_opus = inbox.post(env.run, "opus1", "orchestrator", "wait for opus cooldown")
    m_codex = inbox.post(env.run, "codex1", "orchestrator", "wait for codex cooldown")

    # minder.wake must NOT type into either cooling-down seat.
    minder.wake(env.run)
    assert typed(env) == []
    assert inbox.state_of(env.run, "opus1", m_opus)["state"] == "queued"
    assert inbox.state_of(env.run, "codex1", m_codex)["state"] == "queued"

    # minder.next_wait schedules wakeup at the cooldown expiry rather than spinning at EVERY (60s).
    wait_s = minder.next_wait(env.run, [], {}, started=False, nag_in=600.0, now=now)
    assert 115.0 <= wait_s <= 125.0

    # team send during cooldown keeps messages queued and does not type into either pane.
    capsys.readouterr()
    assert team(env, "send", "opus1", "manual ping opus", "--from", "orchestrator") == 0
    out_opus = capsys.readouterr().out
    assert "cooldown" in out_opus
    assert team(env, "send", "codex1", "manual ping codex", "--from", "orchestrator") == 0
    out_codex = capsys.readouterr().out
    assert "cooldown" in out_codex
    assert typed(env) == []
    assert all(m["state"] == "queued" for m in inbox.listing(env.run, "opus1"))
    assert all(m["state"] == "queued" for m in inbox.listing(env.run, "codex1"))

    # Once cooldown expires, minder.wake delivers the queued messages.
    past = (now - timedelta(seconds=5)).isoformat(timespec="seconds")
    (locks / "down-opus1.json").write_text(json.dumps({"seat": "opus1", "error": "rate_limit", "until": past}))
    (locks / "down-codex1.json").write_text(json.dumps({"seat": "codex1", "error": "rate_limit", "until": past}))
    (env.state / "starts").write_text(f"{B['opus1']} {B['codex1']}\n")
    minder.wake(env.run)
    targets = {c[c.index("-b") + 1] for c in typed(env) if "-b" in c}
    assert {B["opus1"], B["codex1"]} <= targets
    assert inbox.state_of(env.run, "opus1", m_opus)["state"] == "delivered"
    assert inbox.state_of(env.run, "codex1", m_codex)["state"] == "delivered"


# ---------------------------------------------------------------------------- Codex 0.179+ busy

CODEX_0179_WORKING = (
    "• Working (36s • esc to interrupt)\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_WORKING_TIP = (
    "• Working (36s • esc to interrupt)\n"
    "  └ Tip: Use /compact to summarize earlier turns\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_STREAMING = (
    "Here is the summary of the changes.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · esc to interrupt\n"
)
CODEX_0179_STREAMING_WARNINGS = (
    "Here is the summary of the changes.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · esc to interrupt   ⚠ 2 warnings · f2 to view\n"
)
CODEX_0179_STREAMING_TRAILING = (
    "Here is the summary of the changes.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · esc to interrupt · 1 warning\n"
)
CODEX_0179_IDLE = (
    "Done.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_IDLE_WARNINGS = (
    "Done.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts    ⚠ 2 warnings · f2 to view\n"
)
CODEX_0179_PROSE = (
    "You can press esc to interrupt a stuck command.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_PAREN_PROSE = (
    "Use Escape (esc to interrupt) to stop a running command.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_BULLET_PROSE = (
    "• Use Escape (esc to interrupt) to stop a running command.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_FOOTER_PROSE = (
    "Note: Claude shows · esc to interrupt while running.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_FOOTER_SUFFIX_PROSE = (
    "Help: stop a running tool · esc to interrupt\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_WORKING_EXTRA = (
    "• Thinking (12s • esc to interrupt • ctrl+b to background)\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_WORKING_BG = (
    "• Working (13s • esc to interrupt) · 1 background terminal running · /ps to view · /stop to close\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_WORKING_BG_BULLET = (
    "• Working (13s • esc to interrupt) • 2 background terminals running\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_PAREN_TRAILING_WORDS = (
    "• Press (2s • esc to interrupt) when the command hangs.\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)
CODEX_0179_COMPLETED_BULLET = (
    "• Completed checks in 13s · 1 background terminal running\n\n"
    "› Ask Codex to do anything\n\n"
    "  ← for agents · ? for shortcuts\n"
)

CODEX_SEND_ORDERS = [
    lambda r, text: ["--run", r, "send", "codex1", text, "--from", "agent9"],
    lambda r, text: ["--run", r, "send", "--from", "agent9", "codex1", text],
    lambda r, text: ["send", "codex1", text, "--run", r, "--from", "agent9"],
    lambda r, text: ["--run", r, "--seat", "agent9", "send", "codex1", text],
    lambda r, text: ["--run", r, "send", "--seat", "agent9", "codex1", text],
    lambda r, text: ["send", "codex1", text, "--seat", "agent9", "--run", r],
]


@pytest.mark.parametrize(
    "screen",
    [
        CODEX_0179_WORKING,
        CODEX_0179_WORKING_TIP,
        CODEX_0179_WORKING_EXTRA,
        CODEX_0179_WORKING_BG,
        CODEX_0179_WORKING_BG_BULLET,
        CODEX_0179_STREAMING,
        CODEX_0179_STREAMING_WARNINGS,
        CODEX_0179_STREAMING_TRAILING,
    ],
)
def test_codex_0179_busy_shapes_show_busy_and_refuse_clear(env, capsys, screen):
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(screen)
    assert team(env, "status") == 0
    assert "codex1        busy" in capsys.readouterr().out
    assert team(env, "clear", "codex1") == 1
    assert "busy" in capsys.readouterr().err
    assert typed(env) == []


@pytest.mark.parametrize(
    "screen",
    [
        CODEX_0179_WORKING,
        CODEX_0179_WORKING_TIP,
        CODEX_0179_WORKING_BG,
        CODEX_0179_WORKING_BG_BULLET,
        CODEX_0179_STREAMING,
        CODEX_0179_STREAMING_WARNINGS,
        CODEX_0179_STREAMING_TRAILING,
    ],
)
@pytest.mark.parametrize("order", CODEX_SEND_ORDERS)
def test_codex_0179_busy_send_queues_in_inbox_across_option_orders(env, capsys, screen, order):
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(screen)
    assert ht.main(order(str(env.run), f"check T2 {KEY_LIKE}"), sleep=lambda _: None) == 0
    out = capsys.readouterr().out
    assert typed(env) == [] and "queued: it takes it at its next tool call" in out
    [msg] = inbox.listing(env.run, "codex1")
    assert msg["state"] == "queued" and msg["body"] == "[from agent9] check T2 [secret hidden]"


@pytest.mark.parametrize("screen", [
    CODEX_0179_IDLE,
    CODEX_0179_IDLE_WARNINGS,
    CODEX_0179_PROSE,
    CODEX_0179_PAREN_PROSE,
    CODEX_0179_BULLET_PROSE,
    CODEX_0179_PAREN_TRAILING_WORDS,
    CODEX_0179_COMPLETED_BULLET,
    CODEX_0179_FOOTER_PROSE,
    CODEX_0179_FOOTER_SUFFIX_PROSE,
    "Working tree clean\n  gpt-6.2-sol high · Ready · <repo>\n",
])
def test_codex_0179_idle_and_plain_prose_are_not_busy(env, capsys, screen):
    (env.state / "screens" / f"{B['codex1']}.txt").write_text(screen)
    assert team(env, "status") == 0
    assert "codex1        idle" in capsys.readouterr().out
    assert team(env, "clear", "codex1") == 0
    assert [c[-1] for c in typed(env)] == ["/new", "enter"]
    (env.state / "starts").write_text(B["codex1"])
    assert team(env, "send", "codex1", "take T5", "--from", "orchestrator") == 0
    assert [c[-1] for c in typed(env)][-2:] == ["[from orchestrator] take T5", "enter"]
    assert inbox.listing(env.run, "codex1") == []
