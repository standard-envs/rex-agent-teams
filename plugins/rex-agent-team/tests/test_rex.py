"""team.py over Rex, the parts test_team_rex.py leaves out: a long message goes to a file and its
pointer is sent (a Claude seat gets the text too), a closed or refusing block gets nothing (and never
a stray Enter), clear refuses a busy seat, a cursor seat's input is emptied first, the roster's targets and its refusals, one seat's
inbox, discover's refusals and options, and the logbook. Driven through a fake `rex` first on PATH."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import inbox  # noqa: E402
import team as ht  # noqa: E402

# Records every call to calls.jsonl. capture serves screens/<block>.txt (exit 1 for a block in
# `missing`); program_status serves status/<block>; process shows a running claude, or the shell for a
# block in `exited`; send exits 1 for a block in `refuses`; send-key enter on a block in `starts` makes its screen and status busy; ls and
# session inspect serve ls.json and inspect.json.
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
        sys.exit(1)
    p = state / "screens" / (block() + ".txt")
    sys.stdout.write(p.read_text() if p.exists() else "> \n")
elif cmd == "block" and argv[1] == "call" and "program_status" in argv:
    p = state / "status" / block()
    print(json.dumps({"records": [{"state": p.read_text().strip()}] if p.exists() else []}))
elif cmd == "block" and argv[1] == "call" and "process" in argv:  # its Claude runs, or its shell is back
    front = {"pid": 1, "name": "bash"} if block() in listed("exited") else {"pid": 50, "name": "claude"}
    print(json.dumps({"child": {"pid": 1}, "foreground": front}))
elif cmd == "send":
    if block() in listed("refuses"):
        sys.stderr.write("Error: the block is not accepting input\n")
        sys.exit(1)
elif cmd == "send-key":
    if block() in listed("starts") and "enter" in argv:
        (state / "screens" / (block() + ".txt")).write_text(os.environ["FAKE_REX_BUSY"])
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
B = {n: f"block:0000-{n}" for n in ("orch", "opus1", "codex1", "cursor1")}
ROSTER = {
    "run": "mac-1",
    "transport": "rex",
    "session": "session:0000-s",
    "agents": {
        "orchestrator": {"tab_title": "orchestrator", "role": "orchestrator", "block": B["orch"], "command": "claude"},
        "opus1": {"tab_title": "opus1", "block": B["opus1"], "model": "opus", "command": "claude"},
        "codex1": {"tab_title": "codex1", "block": B["codex1"], "model": "sol", "command": "codex"},
        "cursor1": {"tab_title": "cursor1", "block": B["cursor1"], "model": "grok", "command": "cursor-agent"},
    },
}  # fmt: skip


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


def calls(env) -> list[list[str]]:
    f = env.state / "calls.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def typed(env) -> list[list[str]]:
    return [c for c in calls(env) if c[0] in ("send", "send-key")]


def listed(env, name: str, *blocks: str) -> None:
    (env.state / name).write_text(" ".join(blocks))


def team(env, *argv: str) -> int:
    return ht.main(["--run", str(env.run), *argv], sleep=lambda _s: None)


# ------------------------------------------------------------------------------------------ send


def test_a_long_message_goes_to_a_file_and_its_pointer_is_typed(env, capsys):
    listed(env, "starts", B["codex1"])
    assert team(env, "send", "codex1", "line one\nline two", "--from", "orchestrator") == 0
    (msg,) = (env.run / "msgs").iterdir()
    assert msg.read_text() == "line one\nline two\n"
    pointer = f"[from orchestrator] Message in {msg.resolve()}; read it in full."
    assert typed(env)[0] == ["send", "-s", B["codex1"], "-b", B["codex1"], "--", pointer]
    assert f"via {msg}" in capsys.readouterr().out
    log = json.loads((env.run / "messages.jsonl").read_text())
    assert log["file"] == str(msg.resolve()) and log["chars"] == len("line one\nline two")
    assert log["text"] == "line one\nline two"


@pytest.mark.parametrize("text", ["x" * (ht.MAX_LINE + 1), "x" * ht.INLINE, "line one\nline two"])
def test_a_long_message_to_a_claude_seat_arrives_whole_and_names_its_file(env, text):
    (env.state / "status" / B["opus1"]).write_text("working")
    assert team(env, "send", "opus1", text) == 0
    (msg,) = (env.run / "msgs").iterdir()
    (queued,) = inbox.claim(env.run, "opus1")
    assert queued["body"] == f"[from orchestrator] {text}\n(also in {msg.resolve()})"
    assert inbox.render([queued]).endswith(f"(also in {msg.resolve()})")  # the hook hands over its last line
    assert msg.read_text() == text + "\n" and typed(env) == []


@pytest.mark.parametrize(
    "text",
    [
        "x" * (ht.INLINE + 1),
        "red:\ncat: a.py: No such file or directory",
        "red:\npython3: can't open file 'a.py'",
        "red:\n\x1b[31mfailed",
    ],
)
def test_a_message_its_hooks_could_lose_stays_a_pointer_for_a_claude_seat(env, text):
    (env.state / "status" / B["opus1"]).write_text("working")
    assert team(env, "send", "opus1", text) == 0
    (msg,) = (env.run / "msgs").iterdir()
    (queued,) = inbox.listing(env.run, "opus1")
    assert queued["body"] == f"[from orchestrator] Message in {msg.resolve()}; read it in full."
    assert msg.read_text() == text + "\n"


def test_a_secret_in_a_message_handed_over_whole_is_hidden_in_the_inbox_and_the_file(env):
    (env.state / "status" / B["opus1"]).write_text("working")
    key = "ghp_" + "a1B2" * 9
    assert team(env, "send", "opus1", f"use this\n{key}\nthen push") == 0
    (msg,) = (env.run / "msgs").iterdir()
    (queued,) = inbox.listing(env.run, "opus1")
    assert "use this\n[secret hidden]\nthen push" in queued["body"]
    assert msg.read_text() == "use this\n[secret hidden]\nthen push\n"
    assert key not in (env.run / "messages.jsonl").read_text()


def test_an_idle_claude_without_the_hooks_is_typed_the_pointer_of_a_long_message(env):
    (env.state / "status" / B["opus1"]).write_text("idle")
    listed(env, "starts", B["opus1"])
    assert team(env, "send", "opus1", "line one\nline two") == 0
    (msg,) = (env.run / "msgs").iterdir()
    line, enter = [c[-1] for c in typed(env)]
    assert line.startswith(f"[from orchestrator] Message in {msg.resolve()}; read it in full.")
    assert "\n" not in line and "line one" not in line and enter == "enter"


LONG = "line one\nline two"


@pytest.mark.parametrize(
    "argv",
    [
        ("send", "--from", "agent2", "opus1", LONG),
        ("send", "opus1", "--from", "agent2", LONG),
        ("send", "opus1", LONG, "--from", "agent2"),
        ("--seat", "agent2", "send", "opus1", LONG),
        ("send", "--seat", "agent2", "opus1", LONG),
        ("send", "opus1", LONG, "--seat", "agent2"),
    ],
)
def test_a_whole_message_names_its_sender_wherever_the_option_stands(env, argv):
    (env.state / "status" / B["opus1"]).write_text("working")
    assert team(env, *argv) == 0
    (queued,) = inbox.listing(env.run, "opus1")
    assert queued["body"].startswith(f"[from agent2] {LONG}\n(also in ")


def test_a_closed_block_gets_nothing(env, capsys):
    listed(env, "missing", B["codex1"])
    assert team(env, "send", "codex1", "hi") == 1
    assert f"codex1: pane {B['codex1']} is missing" in capsys.readouterr().err
    assert typed(env) == [] and not (env.run / "messages.jsonl").exists()


def test_a_block_that_refuses_the_line_gets_no_enter(env, capsys):
    listed(env, "refuses", B["codex1"])
    assert team(env, "send", "codex1", "hi") == 1
    assert "codex1: rex would not type into its block: Error: the block is not accepting input" in (
        capsys.readouterr().err
    )
    assert [c[0] for c in typed(env)] == ["send"]  # the refused send, and no Enter after it


def test_a_busy_non_claude_seat_gets_an_inbox_message_and_nothing_typed(env, capsys):
    (env.state / "screens" / (B["codex1"] + ".txt")).write_text(CODEX_BUSY)
    assert team(env, "send", "codex1", "take T2", "--from", "orchestrator") == 0
    assert "queued: it takes it at its next tool call" in capsys.readouterr().out
    assert typed(env) == []
    assert [m["body"] for m in inbox.listing(env.run, "codex1")] == ["[from orchestrator] take T2"]


def test_a_non_claude_seat_with_a_draft_is_not_typed_into_and_delivered_once_busy(env, capsys, monkeypatch):
    import minder

    monkeypatch.setenv("TEAM_PAUSE", "0")  # the minder's send is a new process: no test sleep there
    screen = env.state / "screens" / (B["codex1"] + ".txt")
    screen.write_text("earlier output\n› half a thought\n")
    assert team(env, "send", "codex1", "take T2") == 0
    assert "has a draft in its prompt" in capsys.readouterr().out and typed(env) == []
    (held,) = (env.run / ht.WHEN_IDLE).glob("*/*.json")
    minder.deliver(env.run)  # the draft is still there: it stays held
    assert typed(env) == [] and held.exists()
    screen.write_text(CODEX_BUSY)  # sent, and busy again: its inbox
    minder.deliver(env.run)
    assert typed(env) == [] and not held.exists()
    assert [m["body"] for m in inbox.listing(env.run, "codex1")] == ["[from orchestrator] take T2"]


def test_a_non_claude_seat_with_an_open_prompt_is_not_typed_into_but_held_on_request(env, capsys, monkeypatch):
    import minder

    monkeypatch.setenv("TEAM_PAUSE", "0")  # the minder's send is a new process: no test sleep there
    (env.state / "status" / B["codex1"]).write_text("blocked")
    assert team(env, "send", "codex1", "take T2") == 1
    assert "a prompt is open in it" in capsys.readouterr().err and typed(env) == []
    assert team(env, "send", "codex1", "take T2", "--when-idle") == 0
    assert "held for codex1, blocked" in capsys.readouterr().out and typed(env) == []
    (held,) = (env.run / ht.WHEN_IDLE).glob("*/*.json")
    minder.deliver(env.run)  # the prompt is still open: it stays held
    assert typed(env) == [] and held.exists()
    (env.state / "status" / B["codex1"]).write_text("working")  # answered, and busy again: its inbox
    (env.state / "screens" / (B["codex1"] + ".txt")).write_text(CODEX_BUSY)
    minder.deliver(env.run)
    assert typed(env) == [] and not held.exists()
    assert [m["body"] for m in inbox.listing(env.run, "codex1")] == ["[from orchestrator] take T2"]


def test_a_cursor_seats_input_is_emptied_before_the_line(env, capsys, monkeypatch):
    listed(env, "starts", B["cursor1"])
    monkeypatch.setenv("FAKE_REX_BUSY", "⠘⠣ Running\n")  # cursor-agent's working shape
    assert team(env, "send", "cursor1", "take T2", "--from", "orchestrator") == 0
    t = B["cursor1"]
    assert typed(env) == [
        ["send-key", "-s", t, "-b", t, "ctrl+u"],
        ["send", "-s", t, "-b", t, "--", "[from orchestrator] take T2"],
        ["send-key", "-s", t, "-b", t, "enter"],
    ]


START = "/rex-agent-team:start-team here's an issue: https://example.com/1"


def test_a_launch_prompt_that_is_a_slash_command_is_typed_as_written(env):
    """A Claude lead's messages go to its inbox, where a slash command is text and never runs."""
    listed(env, "starts", B["orch"])
    assert team(env, "send", "orchestrator", START, "--from", "launcher") == 0
    assert [c[-1] for c in typed(env)] == [START, "enter"]
    assert inbox.listing(env.run, "orchestrator") == []


@pytest.mark.parametrize("sender,text", [("launcher", "look at the /docs folder"), ("opus1", START)])
def test_only_a_launch_prompt_runs_a_command(env, sender, text):
    team(env, "send", "orchestrator", text, "--from", sender)
    assert typed(env)[0][-1].startswith(f"[from {sender}] {text}")


@pytest.mark.parametrize("rest", ["line one\nline two", "x" * ht.MAX_LINE])
def test_a_launch_commands_long_text_goes_to_a_file_it_names(env, rest):
    listed(env, "starts", B["orch"])
    assert team(env, "send", "orchestrator", f"/start-team {rest}", "--from", "launcher") == 0
    (msg,) = (env.run / "msgs").iterdir()
    assert msg.read_text() == f"/start-team {rest}\n"
    assert typed(env)[0][-1] == f"/start-team Message in {msg.resolve()}; read it in full."


def test_a_launch_prompt_waits_for_the_leads_input_box(env):
    """It is sent seconds after the launch line is typed, while the CLI still starts."""
    screen = env.state / "screens" / (B["orch"] + ".txt")
    screen.write_text("$ claude --model opus\n")
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 2:
            assert typed(env) == []
            screen.write_text(IDLE)

    listed(env, "starts", B["orch"])
    assert ht.main(["--run", str(env.run), "send", "orchestrator", START, "--from", "launcher"], sleep=sleep) == 0
    assert [c[-1] for c in typed(env)] == [START, "enter"]


def test_a_launch_prompt_is_held_when_the_lead_shows_no_input_box(env, capsys, monkeypatch):
    monkeypatch.setattr(ht, "READY_WAIT", 1)
    (env.state / "screens" / (B["orch"] + ".txt")).write_text("$ claude --model opus\n")
    assert team(env, "send", "orchestrator", START, "--from", "launcher") == 0
    assert "held for orchestrator" in capsys.readouterr().out
    (held,) = (env.run / ht.WHEN_IDLE / "orchestrator").glob("*.json")
    assert json.loads(held.read_text())["text"] == START
    assert team(env, "send", "orchestrator", START, "--from", "launcher", "--held") == 1  # the minder keeps it
    assert typed(env) == []


def test_the_minders_retry_of_a_held_launch_prompt_checks_once(env):
    """The minder sends held messages in its own loop, so a wait there holds up the whole team's checks."""
    (env.state / "screens" / (B["orch"] + ".txt")).write_text("$ claude --model opus\n")
    slept = []
    assert ht.main(["--run", str(env.run), "send", "orchestrator", START, "--from", "launcher", "--held"], sleep=slept.append) == 1
    assert slept == []


def test_a_launch_prompt_is_not_typed_into_the_shell_of_a_cli_that_has_exited(env, capsys, monkeypatch):
    """Its last input box is still on the screen, and the shell would run what follows a `;`."""
    monkeypatch.setattr(ht, "READY_WAIT", 1)
    listed(env, "exited", B["orch"])
    assert team(env, "send", "orchestrator", f"{START}; whoami", "--from", "launcher") == 0
    assert "held for orchestrator" in capsys.readouterr().out
    assert typed(env) == []


@pytest.mark.parametrize("box,enters", [("/rex-agent-team:start-team here's an", 1), ("/rex-agent-team:stop", 0)])
def test_enter_is_pressed_again_only_when_our_command_is_still_in_the_box(env, box, enters):
    """A command list opened by the slash can take the first Enter."""
    (env.state / "screens" / (B["orch"] + ".txt")).write_text(f"out\n\n> {box}\n  issue: https://example.com/1\n")
    lead = ht.Agent({"tab_title": "orchestrator", "block": B["orch"], "command": "agy"}, transport="rex")
    ht.after_typing(ht.Rex(), lead, lambda _s: None, 0, START)
    assert [c[-1] for c in typed(env)] == ["enter"] * enters


# ----------------------------------------------------------------------------------------- clear


def test_clear_refuses_a_busy_or_blocked_seat_unless_forced(env, capsys):
    (env.state / "status" / B["opus1"]).write_text("working")
    assert team(env, "clear", "opus1") == 1
    assert "opus1: busy; wait for its reply or pass --force" in capsys.readouterr().err
    (env.state / "status" / B["opus1"]).write_text("blocked")
    assert team(env, "clear", "opus1") == 1
    assert "a prompt is open in it" in capsys.readouterr().err
    assert typed(env) == []
    assert team(env, "clear", "opus1", "--force") == 0
    assert [c[-1] for c in typed(env)] == ["/clear", "enter"]


def test_clear_into_a_refusing_block_gets_no_enter(env, capsys):
    listed(env, "refuses", B["codex1"])
    assert team(env, "clear", "codex1") == 1
    assert "codex1: rex would not type /new" in capsys.readouterr().err
    assert [c[0] for c in typed(env)] == ["send"]


def test_clear_never_goes_into_the_callers_own_block(env, capsys, monkeypatch):
    monkeypatch.setenv("REX_BLOCK", B["opus1"])
    assert team(env, "clear", "opus1") == 1
    assert f"opus1: {B['opus1']} is your own block" in capsys.readouterr().err
    assert typed(env) == []


def test_a_background_run_tells_the_seat_whose_pane_started_it(env, monkeypatch):
    """`board ran --bg` sends from the seat's own pane when the run ends: it is the board, not that seat."""
    monkeypatch.setenv("REX_BLOCK", B["codex1"])
    (env.state / "screens" / (B["codex1"] + ".txt")).write_text(CODEX_BUSY)
    assert team(env, "send", "codex1", "T1: exit 0", "--from", "board") == 0
    assert [m["body"] for m in inbox.listing(env.run, "codex1")] == ["[from board] T1: exit 0"]  # busy: its inbox
    assert typed(env) == []


# ---------------------------------------------------------------------------------------- roster


def test_roster_shows_blocks_and_a_bad_roster_exits_2(env, capsys):
    assert team(env, "roster", "--json") == 0
    rows = {r["tab"]: (r["target"], r["harness"]) for r in json.loads(capsys.readouterr().out)}
    assert rows["opus1"] == (B["opus1"], "claude") and rows["cursor1"] == (B["cursor1"], "cursor-agent")
    (env.run / "agents.json").write_text(json.dumps({**ROSTER, "transport": "zellij"}))
    assert team(env, "status") == 2
    assert "transport 'zellij' is not one of" in capsys.readouterr().err
    no_block = {**ROSTER, "agents": {"x1": {"tab_title": "x1", "surface": "surface:1", "command": "claude"}}}
    (env.run / "agents.json").write_text(json.dumps(no_block))
    assert team(env, "roster") == 2
    assert "needs tab_title and block" in capsys.readouterr().err


def test_inbox_lists_one_seats_messages(env, capsys):
    inbox.post(env.run, "opus1", "orchestrator", "[from orchestrator] first")
    inbox.post(env.run, "opus1", "agent2", "[from agent2] second")
    assert team(env, "inbox", "opus1") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].split()[:3] == ["id", "state", "from"]
    assert any("queued" in ln and "[from agent2] second" in ln for ln in out[1:])
    assert team(env, "inbox", "codex1") == 0
    assert capsys.readouterr().out.strip() == "no messages"


# -------------------------------------------------------------------------------------- discover


def window(label: str, block: str, creator: str = "com.superlogical.terminal") -> dict:
    return {"window_id": f"window:{label}", "label": label,
            "layers": [{"blocks": [{"block_id": block, "creator_name": creator}]}]}


def session(env, *windows: dict, label: str = "Fixing reads", sid: str = "session:9") -> None:
    (env.state / "ls.json").write_text(json.dumps({"sessions": [{"session_id": sid, "label": label}]}))
    (env.state / "inspect.json").write_text(json.dumps({"session_id": sid, "windows": list(windows)}))


def test_discover_skips_unknown_prefixes_and_writes_where_asked(env, capsys):
    session(env, window("orchestrator", "block:o"), window("opus1", "block:a"),
            window("cursor2", "block:c"), window("foo1", "block:f"), window("notes", "block:n"),
            window("sonnet3", "block:w", creator="com.superlogical.web"))
    out = env.tmp / "team" / "agents.json"
    assert ht.main(["discover", "--rex", "session:9", "--name", "mac-1", "--out", str(out)]) == 0
    printed = capsys.readouterr()
    assert printed.out.strip() == f"wrote {out}: 2 seats, orchestrator block:o"
    assert "skipped foo1: unknown harness prefix" in printed.err and "notes" not in printed.err
    data = json.loads(out.read_text())
    assert (data["run"], data["session"]) == ("mac-1", "session:9") and "rex_server" not in data
    assert {k: (v["block"], v["command"], v["model"]) for k, v in data["agents"].items()} == {
        "orchestrator": ("block:o", "claude", ""),
        "opus1": ("block:a", "claude", "opus"),
        "cursor2": ("block:c", "cursor-agent", "cursor"),
    }  # a window with no terminal (sonnet3, a web view) is no seat
    (env.run / "agents.json").write_text(out.read_text())
    assert team(env, "roster") == 0  # the roster works with the other commands


def test_discover_takes_the_callers_block_or_orchestrator_as_the_orchestrator(env, capsys, monkeypatch):
    session(env, window("opus1", "block:a"), window("codex2", "block:c"))
    assert ht.main(["discover", "--rex", "Fixing reads", "--name", "r"]) == 2
    assert "no orchestrator: name a window orchestrator or pass --orchestrator" in capsys.readouterr().err
    monkeypatch.setenv("REX_BLOCK", "block:me")
    assert ht.main(["discover", "--rex", "Fixing reads", "--name", "r"]) == 0
    assert json.loads(capsys.readouterr().out)["agents"]["orchestrator"]["block"] == "block:me"
    assert ht.main(["discover", "--rex", "Fixing reads", "--name", "r", "--orchestrator", "block:a"]) == 0
    agents = json.loads(capsys.readouterr().out)["agents"]
    assert agents["orchestrator"]["block"] == "block:a" and "opus1" not in agents  # it is not a seat too


def test_discover_on_another_host_asks_that_host_and_records_it(env, capsys, monkeypatch):
    monkeypatch.setenv("REX_BLOCK", "block:me")  # this Mac's block is never the host's orchestrator
    session(env, window("opus1", "block:a"))
    assert ht.main(["discover", "--rex", "Fixing reads", "--server", "studio", "--name", "r"]) == 2
    assert "no orchestrator" in capsys.readouterr().err
    argv = ["discover", "--rex", "Fixing reads", "--server", "studio", "--name", "r", "--orchestrator", "block:o"]
    assert ht.main(argv) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["rex_server"] == "studio" and data["agents"]["orchestrator"]["block"] == "block:o"
    assert all(c[:2] == ["-S", "studio"] for c in calls(env))


def test_discover_refuses_an_unknown_session_a_seatless_one_and_a_shared_label(env, capsys):
    session(env, window("orchestrator", "block:o"), window("notes", "block:n"))
    assert ht.main(["discover", "--rex", "nope", "--name", "r"]) == 2
    assert "no Rex session 'nope'" in capsys.readouterr().err
    assert ht.main(["discover", "--rex", "Fixing reads", "--name", "r"]) == 2
    assert "no seat windows in Fixing reads" in capsys.readouterr().err
    two = [{"session_id": "session:1", "label": "Fixing reads"}, {"session_id": "session:2", "label": "Fixing reads"}]
    (env.state / "ls.json").write_text(json.dumps({"sessions": two}))
    assert ht.main(["discover", "--rex", "Fixing reads", "--name", "r"]) == 2
    assert "2 Rex sessions are labelled 'Fixing reads'" in capsys.readouterr().err


# ------------------------------------------------------------------------------------------- log


def test_log_appends_one_row_and_keeps_the_table_intact(env, capsys):
    (env.run / "logbook.md").write_text("| Time | Seat · PR | Event | Detail |\n|---|---|---|---|\n")
    assert team(env, "log", "opus1", "PR open", "https://x/pull/7 | ready", "--pr", "07") == 0
    assert team(env, "log", "orchestrator", "merged", "07 at abc123") == 0
    rows = (env.run / "logbook.md").read_text().splitlines()[2:]
    assert len(rows) == 2
    assert rows[0].endswith("| opus1 · PR 07 | PR open | https://x/pull/7 / ready |")
    assert rows[1].endswith("| orchestrator | merged | 07 at abc123 |")
    assert all(r.count("|") == 5 for r in rows)


def test_log_refuses_bad_fields_and_a_missing_logbook(env, capsys):
    assert team(env, "log", "opus1", "done", "x") == 2  # no logbook yet
    (env.run / "logbook.md").write_text("")
    assert team(env, "log", "opus1", "done", "two\nlines") == 2
    assert team(env, "log", "opus1", "done\nrm -rf", "x") == 2
    assert team(env, "log", "opus1", "done", "bell\x07") == 2
    assert team(env, "log", "opus1", "done", "  ") == 2
    assert team(env, "log", "opus1", "done", "x", "--pr", "12\n| a | b | c | d |") == 2
    assert (env.run / "logbook.md").read_text() == ""
