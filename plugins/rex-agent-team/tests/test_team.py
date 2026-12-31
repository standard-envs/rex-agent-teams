"""team: roster, status, send, clear, peek, tally and init, driven through a fake `tmux` first on PATH."""

from __future__ import annotations

import fcntl
import itertools
import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import team as ht

# Codex's /new asks where the new conversation runs; the row Enter picks is highlighted
CODEX_MENU = (
    "  Where should the new conversation run?\n"
    "› 1. Use current Git worktree  Keep using the current working directory\n"
    "  2. Create new Git worktree   Create a separate checkout of this repository in another directory\n"
    "  enter select · esc back\n"
)

FIXTURE = Path(__file__).parent / "fixtures" / "team-agents.json"

# Records every call to calls.jsonl; capture-pane serves panes/<target>.txt; targets listed in
# `missing` fail display-message; FAKE_TMUX_FAIL_SEND makes send-keys fail; each Enter sent to a
# target with enters/<target>.json shows the next screen of the list in it.
FAKE_TMUX = r"""#!{python}
import json, os, sys
from pathlib import Path

state = Path(os.environ["FAKE_TMUX_STATE"])
argv = sys.argv[1:]
with (state / "calls.jsonl").open("a") as f:
    f.write(json.dumps({{"argv": argv}}) + "\n")
args = argv[2:] if argv[:1] == ["-L"] else argv
target = args[args.index("-t") + 1] if "-t" in args else ""
if args[0] == "display-message":
    missing = (state / "missing").read_text().split() if (state / "missing").exists() else []
    if target in missing:
        sys.stderr.write("can't find pane\n")
        sys.exit(1)
    print(target)
elif args[0] == "capture-pane":
    pane = state / "panes" / (target + ".txt")
    sys.stdout.write(pane.read_text() if pane.exists() else "> \n")
elif args[0] == "send-keys":
    if os.environ.get("FAKE_TMUX_FAIL_SEND"):
        sys.exit(1)
    queued = state / "enters" / (target + ".json")
    if args[-1] == "Enter" and queued.exists():
        screens = json.loads(queued.read_text())
        if screens:
            (state / "panes" / (target + ".txt")).write_text(screens.pop(0))
            queued.write_text(json.dumps(screens))
"""

IDLE = "some earlier output\n\n> \n  ? for shortcuts\n"
# Records its argv to scp.jsonl; serves the file that scp-files.json maps the source spec to, else
# fails the way scp does.
FAKE_SCP = r"""#!{python}
import json, os, shutil, sys
from pathlib import Path

state = Path(os.environ["FAKE_TMUX_STATE"])
argv = sys.argv[1:]
with (state / "scp.jsonl").open("a") as f:
    f.write(json.dumps(argv) + "\n")
served = state / "scp-files.json"
files = json.loads(served.read_text()) if served.exists() else {{}}
src, dest = argv[-2], argv[-1]
if src not in files:
    sys.stderr.write("scp: " + src.split(":", 1)[1] + ": No such file or directory\n")
    sys.exit(1)
shutil.copyfile(files[src], dest)
"""

BUSY_BY = {
    "claude": "doing a thing\n  \u23f5\u23f5 bypass permissions on (shift+tab to cycle) \u00b7 esc to interrupt\n",
    "codex": "output\n\n  gpt-6.2-sol high \u00b7 Working \u00b7 ~/x\n",
    "agy": "output\n\u280b Generating...\n> \n",
    "grok": "output\n\u2819 Waiting for response\n> \n",
}
BUSY = BUSY_BY["claude"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = tmp_path / "tmux-state"
    (state / "panes").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "tmux"
    fake.write_text(FAKE_TMUX.format(python=sys.executable))
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    fake_scp = bindir / "scp"
    fake_scp.write_text(FAKE_SCP.format(python=sys.executable))
    fake_scp.chmod(fake_scp.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:{__import__('os').environ['PATH']}")
    monkeypatch.setenv("FAKE_TMUX_STATE", str(state))
    monkeypatch.setenv(
        "HOME", str(tmp_path / "home")
    )  # a ~/ roster is never a real local file
    monkeypatch.delenv("TEAM_TMUX", raising=False)
    monkeypatch.delenv("TEAM_RUN", raising=False)
    monkeypatch.delenv("TEAM_FROM", raising=False)
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.delenv("TEAM_PAUSE", raising=False)
    run = tmp_path / "run"
    run.mkdir()
    shutil.copy(FIXTURE, run / "agents.json")
    return type("Env", (), {"state": state, "run": run, "tmp": tmp_path})


def calls(env):
    f = env.state / "calls.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def keys(env):
    """The send-keys calls, with the `-L socket` prefix dropped."""
    return [
        c["argv"][2:] for c in calls(env) if "argv" in c and c["argv"][2] == "send-keys"
    ]


def pane(env, target, text):
    (env.state / "panes" / f"{target}.txt").write_text(text)


def team(env, *argv, sleep=None):
    return ht.main(["--run", str(env.run), *argv], sleep=sleep or (lambda s: None))


def logged_sleep(env):
    def sleep(seconds):
        with (env.state / "calls.jsonl").open("a") as f:
            f.write(json.dumps({"sleep": seconds}) + "\n")

    return sleep


# --------------------------------------------------------------------------------------- roster


def test_roster_dict_shape(env, capsys):
    assert team(env, "roster", "--json") == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["tab"] for r in rows] == [
        "orchestrator",
        "agent1",
        "agent2",
        "agent4",
        "agent7",
        "agent10",
    ]
    assert {r["tab"]: r["harness"] for r in rows} == {
        "orchestrator": "claude",
        "agent1": "claude",
        "agent2": "claude",
        "agent4": "codex",
        "agent7": "agy",
        "agent10": "grok",
    }
    assert (
        rows[3]["target"] == "%27"
        and rows[3]["model"] == "gpt-6.2-sol"
        and rows[0]["role"] == "orchestrator"
    )


def test_roster_list_shape(env, capsys):
    agents = list(json.loads(FIXTURE.read_text())["agents"].values())
    (env.run / "agents.json").write_text(json.dumps(agents))
    assert team(env, "roster") == 0
    out = capsys.readouterr().out
    assert "agent4" in out and "codex" in out and "%27" in out
    assert team(env, "send", "agent4", "hi") == 0
    assert calls(env)[0]["argv"][:2] == [
        "-L",
        "default",
    ]  # no tmux_socket in a list: the default socket


def test_unknown_tab_and_missing_run(env, capsys):
    assert team(env, "peek", "agent99") == 2
    assert "unknown tab" in capsys.readouterr().err
    assert ht.main(["roster"]) == 2
    assert "TEAM_RUN" in capsys.readouterr().err


def test_run_from_env_and_socket(env, monkeypatch, capsys):
    monkeypatch.setenv("TEAM_RUN", str(env.run))
    assert ht.main(["status"]) == 0
    assert calls(env)[0]["argv"][:2] == ["-L", "default"]
    # --run is also accepted after the subcommand
    assert ht.main(["roster", "--run", str(env.run)]) == 0


def test_tmux_command_from_env(env, monkeypatch):
    monkeypatch.setenv("TEAM_TMUX", "tmux --marker")
    team(env, "status")
    assert calls(env)[0]["argv"][:3] == ["--marker", "-L", "default"]


# --------------------------------------------------------------------------------------- status


def test_status_idle_busy_missing(env, capsys):
    pane(env, "%24", IDLE)
    pane(env, "%25", BUSY)
    (env.state / "missing").write_text("%27")
    assert team(env, "status") == 1
    out = dict(ln.split() for ln in capsys.readouterr().out.splitlines()[1:])
    assert (
        out["agent1"] == "idle"
        and out["agent2"] == "busy"
        and out["agent4"] == "missing"
    )


def state_of(env, tab):
    return ht.pane_state(
        ht.Tmux("default"), ht.load_roster(env.run / "agents.json").find(tab)
    )


TARGETS = {"agent1": "%24", "agent4": "%27", "agent7": "%30", "agent10": "%33"}


@pytest.mark.parametrize(
    "tab,text",
    [
        ("agent1", BUSY_BY["claude"]),
        ("agent4", BUSY_BY["codex"]),
        ("agent7", BUSY_BY["agy"]),
        ("agent7", "out\n⠙ Running command: ls\n> \n"),
        ("agent7", "out\n  esc to cancel\n> \n"),
        ("agent10", BUSY_BY["grok"]),
        ("agent10", "out\n⠋ Thinking\n> \n"),
    ],
)
def test_busy_shape_per_harness(env, tab, text):
    pane(env, TARGETS[tab], text)
    assert state_of(env, tab) == "busy"


@pytest.mark.parametrize(
    "tab,text",
    [
        (
            "agent1",
            "Working tree clean\n> \n  ⏵⏵ bypass permissions on (shift+tab to cycle)\n",
        ),
        ("agent1", "Generating a report is done\nWaiting for response from you\n"),
        ("agent4", "Working tree clean\n  gpt-6.2-sol high · Ready · ~/x\n"),
        ("agent4", "I am Working on it\nesc to interrupt is a Claude thing\n"),
        ("agent7", "Working tree clean\nGenerating docs is next\nesc to dismiss\n> \n"),
        ("agent10", "Working tree clean\nWaiting for response is a phrase\n> \n"),
    ],
)
def test_plain_reply_text_is_not_busy(env, tab, text):
    pane(env, TARGETS[tab], text)
    assert state_of(env, tab) == "idle"


def test_busy_shape_far_up_is_not_busy(env):
    pane(env, "%24", BUSY_BY["claude"] + "line\n" * 8)
    assert state_of(env, "agent1") == "idle"
    pane(env, "%24", BUSY_BY["claude"] + "line\n" * 7)
    assert state_of(env, "agent1") == "busy"


# ----------------------------------------------------------------------------------------- send


def test_send_text_then_enter_as_two_calls_with_a_pause(env, capsys):
    pane(env, "%27", IDLE)
    assert (
        team(
            env,
            "send",
            "agent4",
            "run the gate for foo",
            "--from",
            "orchestrator",
            sleep=logged_sleep(env),
        )
        == 0
    )
    seq = [c.get("argv", c) for c in calls(env)]
    sends = [
        i for i, c in enumerate(seq) if isinstance(c, list) and c[2] == "send-keys"
    ]
    assert len(sends) == 2
    assert seq[sends[0]][2:] == [
        "send-keys",
        "-t",
        "%27",
        "-l",
        "--",
        "[from orchestrator] run the gate for foo",
    ]
    assert seq[sends[1]][2:] == ["send-keys", "-t", "%27", "Enter"]
    assert seq[sends[0] + 1] == {"sleep": 1.0} and sends[1] == sends[0] + 2
    row = json.loads((env.run / "messages.jsonl").read_text())
    assert (
        row["from"] == "orchestrator"
        and row["to"] == "agent4"
        and row["chars"] == 20
        and row["file"] is None
    )
    assert row["utc"].endswith("Z")


def test_pause_from_env(env, monkeypatch):
    monkeypatch.setenv("TEAM_PAUSE", "0.25")
    seen = []
    team(env, "send", "agent4", "hi", sleep=seen.append)
    assert seen == [0.25]


def test_send_message_from_stdin(env, monkeypatch):
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO("from stdin\n"))
    assert team(env, "send", "agent4", "-", "--from", "agent2") == 0
    assert keys(env)[0][-1] == "[from agent2] from stdin"


@pytest.mark.parametrize(
    "tab,target", [("agent4", "%27"), ("agent7", "%30"), ("agent10", "%33")]
)
def test_send_types_into_a_busy_non_claude_seat_for_its_own_queue(env, capsys, tab, target):
    pane(
        env,
        target,
        BUSY_BY[{"agent4": "codex", "agent7": "agy", "agent10": "grok"}[tab]],
    )
    assert team(env, "send", tab, "hello", "--from", "agent2") == 0
    assert "queued, not delivered" in capsys.readouterr().out
    assert [k[-1] for k in keys(env)][-2:] == ["[from agent2] hello", "Enter"]
    assert (env.run / "messages.jsonl").exists()
    assert team(env, "send", tab, "again", "--force") == 0  # still accepted, no longer needed


def test_send_to_busy_claude_is_queued(env, capsys):
    pane(env, "%25", BUSY)
    assert team(env, "send", "agent2", "hello") == 0
    assert "queued" in capsys.readouterr().out
    assert [k[-1] for k in keys(env)] == ["[from orchestrator] hello", "Enter"]
    assert (env.run / "messages.jsonl").exists()
    pane(env, "%25", IDLE)
    team(env, "send", "agent2", "again")
    assert "queued" not in capsys.readouterr().out


def test_concurrent_sends_to_one_tab_never_interleave(env):
    import threading
    import time

    sleep = lambda s: time.sleep(0.15)
    threads = [
        threading.Thread(
            target=team,
            args=(env, "send", "agent4", f"msg {i}", "--from", f"s{i}"),
            kwargs={"sleep": sleep},
        )
        for i in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    sent = [k[-1] for k in keys(env)]
    assert len(sent) == 4
    assert sent[1] == sent[3] == "Enter"
    assert (
        sent[0] != sent[2]
        and sent[0].startswith("[from s")
        and sent[2].startswith("[from s")
    )
    assert len((env.run / "messages.jsonl").read_text().splitlines()) == 2


def test_lock_timeout_exits_1(env, monkeypatch, capsys):
    import fcntl

    (env.run / "locks").mkdir()
    monkeypatch.setenv("TEAM_LOCK_WAIT", "0.2")
    with (env.run / "locks" / "agent4.lock").open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert team(env, "send", "agent4", "hi") == 1
        assert team(env, "clear", "agent4") == 1
        assert team(env, "send", "agent1", "other tab is not blocked") == 0
    assert "lock" in capsys.readouterr().err
    assert [k[-1] for k in keys(env)][-2:] == [
        "[from orchestrator] other tab is not blocked",
        "Enter",
    ]
    assert len(keys(env)) == 2


def test_send_refuses_missing_pane_even_with_force(env, capsys):
    (env.state / "missing").write_text("%25")
    assert team(env, "send", "agent2", "hello", "--force") == 1
    assert "missing" in capsys.readouterr().err
    assert keys(env) == []


def test_long_message_goes_to_a_file(env):
    long = "x" * 601
    assert team(env, "send", "agent1", long, "--from", "agent2") == 0
    files = list((env.run / "msgs").glob("*-agent1.md"))
    assert len(files) == 1 and files[0].read_text() == long + "\n"
    line = keys(env)[0][-1]
    assert line == f"[from agent2] Message in {files[0].resolve()}; read it in full."
    row = json.loads((env.run / "messages.jsonl").read_text())
    assert row["file"] == str(files[0].resolve()) and row["chars"] == 601


def test_600_chars_stay_inline(env):
    assert team(env, "send", "agent1", "y" * 600) == 0
    assert not (env.run / "msgs").exists()
    assert keys(env)[0][-1].endswith("y" * 600)


def test_multiline_message_goes_to_a_file_and_one_line_is_sent(env):
    assert team(env, "send", "agent1", "line one\nline two") == 0
    (f,) = (env.run / "msgs").glob("*-agent1.md")
    assert f.read_text() == "line one\nline two\n"
    sent = keys(env)
    assert len(sent) == 2 and "\n" not in sent[0][-1]


def test_two_long_messages_in_one_second_do_not_overwrite(env, monkeypatch):
    monkeypatch.setattr(
        ht, "utc_stamp", lambda: "20261118T120000Z"
    )  # the same second, always
    team(env, "send", "agent1", "a\nb")
    team(env, "send", "agent1", "c\nd")
    assert len(list((env.run / "msgs").glob("*-agent1*.md"))) == 2


def test_default_sender_and_env_sender(env, monkeypatch):
    team(env, "send", "agent1", "hi")
    assert keys(env)[0][-1] == "[from orchestrator] hi"
    monkeypatch.setenv("TEAM_FROM", "agent7")
    team(env, "send", "agent1", "hi")
    assert keys(env)[2][-1] == "[from agent7] hi"


def test_a_seat_orchestra_started_signs_with_its_team_seat(env, monkeypatch):
    monkeypatch.setenv("TEAM_SEAT", "agent7")
    team(env, "send", "agent1", "hi")
    assert keys(env)[0][-1] == "[from agent7] hi"


def test_the_harness_is_the_cli_even_from_a_full_path():
    raw = {
        "tab_title": "agent1",
        "tmux_target": "a:1",
        "command": "/opt/homebrew/bin/claude -c",
    }
    assert ht.Agent(raw).harness == "claude"
    assert ht.Agent({**raw, "command": "", "cli": "codex"}).harness == "codex"


@pytest.mark.parametrize(
    "bad",
    [
        "\x1b[2J",
        "a\x00b",
        "bell\x07",
        "x\x7fy",
        "c1\x85",
        "ls\u2028x",
        "ps\u2029x",
        "back\x08",
    ],
)
def test_control_characters_in_the_message_are_refused(env, capsys, bad):
    assert team(env, "send", "agent1", f"hello {bad} there") == 2
    assert "control character" in capsys.readouterr().err
    assert calls(env) == [] and not (env.run / "messages.jsonl").exists()


@pytest.mark.parametrize("bad", ["\x1b[31m", "x\u2028", "y\x85"])
def test_control_characters_in_the_sender_are_refused(env, monkeypatch, capsys, bad):
    assert team(env, "send", "agent1", "hi", "--from", f"s{bad}") == 2
    monkeypatch.setenv("TEAM_FROM", f"s{bad}")
    assert team(env, "send", "agent1", "hi") == 2
    # even when the message itself would go to a file
    assert team(env, "send", "agent1", "a\nb") == 2
    assert calls(env) == [] and not (env.run / "msgs").exists()


def test_tab_and_newline_stay_allowed(env):
    assert team(env, "send", "agent1", "a\tb") == 0
    assert team(env, "send", "agent1", "a\r\nb") == 0
    (f,) = (env.run / "msgs").glob("*.md")
    assert f.read_text() == "a\nb\n"


def test_pointer_file_name_is_sanitized_like_the_lock(env):
    agents = json.loads(FIXTURE.read_text())
    agents["agents"]["agent1"]["tab_title"] = "ag/ent 1:x"
    (env.run / "agents.json").write_text(json.dumps(agents))
    assert team(env, "send", "ag/ent 1:x", "a\nb") == 0
    (f,) = (env.run / "msgs").glob("*.md")
    assert f.name.endswith("-ag_ent_1_x.md")
    assert (env.run / "locks" / "ag_ent_1_x.lock").exists()


def test_unwritable_msgs_dir_is_an_error_and_releases_the_lock(env, capsys):
    (env.run / "msgs").write_text("a file where the directory should be")
    assert team(env, "send", "agent1", "a\nb") == 2
    assert "cannot write the message file" in capsys.readouterr().err
    assert keys(env) == []
    # the lock was released: an inline send to the same tab goes straight through
    assert team(env, "send", "agent1", "inline") == 0


def test_tmux_send_failure_is_an_environment_error(env, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_TMUX_FAIL_SEND", "1")
    assert team(env, "send", "agent1", "hi") == 2
    assert "send-keys failed" in capsys.readouterr().err
    assert not (env.run / "messages.jsonl").exists()


# ---------------------------------------------------------------------------------------- clear


@pytest.mark.parametrize(
    "tab,target,command",
    [
        ("agent1", "%24", "/clear"),
        ("agent4", "%27", "/new"),
        ("agent7", "%30", "/clear"),
        ("agent10", "%33", "/clear"),
    ],
)
def test_clear_per_harness(env, tab, target, command):
    assert team(env, "clear", tab, sleep=logged_sleep(env)) == 0
    sent = keys(env)
    assert sent[0] == ["send-keys", "-t", target, "-l", "--", command]
    assert sent[1] == ["send-keys", "-t", target, "Enter"]
    assert {"sleep": 1.0} in calls(env)


def test_clear_refuses_busy_unless_forced(env, capsys):
    pane(env, "%27", BUSY_BY["codex"])
    assert team(env, "clear", "agent4") == 1
    assert keys(env) == []
    assert team(env, "clear", "agent4", "--force") == 0
    assert keys(env)[0][-1] == "/new"


def test_clear_presses_enter_on_the_menu_a_codex_seat_opens_in_tmux(env, capsys):
    (env.state / "enters").mkdir()
    (env.state / "enters" / "%27.json").write_text(json.dumps([CODEX_MENU, IDLE]))
    assert team(env, "clear", "agent4") == 0
    assert [k[-1] for k in keys(env)] == ["/new", "Enter", "Enter"]
    assert capsys.readouterr().out.strip() == "cleared agent4 (/new)"


def test_clear_unknown_harness(env, capsys):
    agents = json.loads(FIXTURE.read_text())
    agents["agents"]["agent4"]["command"] = "mystery --x"
    (env.run / "agents.json").write_text(json.dumps(agents))
    assert team(env, "clear", "agent4") == 2
    assert "no clear command" in capsys.readouterr().err


# ----------------------------------------------------------------------------------------- peek


def test_peek_last_non_blank_lines(env, capsys):
    pane(env, "%24", "\n".join(f"line {i}" if i % 2 else "" for i in range(40)) + "\n")
    assert team(env, "peek", "agent1", "-n", "3") == 0
    assert capsys.readouterr().out.splitlines() == ["line 35", "line 37", "line 39"]


def test_peek_defaults_to_30_lines(env, capsys):
    pane(env, "%24", "".join(f"line {i}\n" for i in range(100)))
    assert team(env, "peek", "agent1") == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 30 and out[0] == "line 70" and out[-1] == "line 99"


def test_peek_missing_pane(env, capsys):
    (env.state / "missing").write_text("%24")
    assert team(env, "peek", "agent1") == 1


# ----------------------------------------------------------------------------------------- tally


def ledger(env, rows):
    (env.run / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


DATASETS = itertools.count()


def row(
    tab,
    step,
    outcome,
    rework=0,
    later=0,
    start="2026-11-18T10:00:00Z",
    end="2026-11-18T10:30:00Z",
    rnd=1,
    model="m",
    dataset=None,
):
    # each call is its own assignment unless a dataset is given
    dataset = dataset or f"d{next(DATASETS)}"
    return {
        "round": rnd, "dataset": dataset, "step": step, "tab": tab, "model": model,
        "started": start, "ended": end, "outcome": outcome,
        "rework_rounds": rework, "defects_found_later": later,
    }  # fmt: skip


def test_tally_numbers(env, capsys):
    ledger(
        env,
        [
            row(
                "agent2",
                "build",
                "pass",
                0,
                0,
                end="2026-11-18T10:20:00Z",
                model="sonnet",
            ),
            row(
                "agent2",
                "build",
                "pass",
                2,
                1,
                end="2026-11-18T11:00:00Z",
                model="sonnet",
            ),
            row(
                "agent2",
                "build",
                "fail",
                1,
                0,
                end="2026-11-18T10:40:00Z",
                model="sonnet",
            ),
            row("agent2", "build", None, 0, 0, end=None, model="sonnet"),
            row(
                "agent1",
                "review",
                "pass",
                0,
                0,
                end="2026-11-18T10:10:00Z",
                model="opus",
            ),
            row(
                "agent1",
                "review",
                "escalated",
                1,
                2,
                end="2026-11-18T10:50:00Z",
                model="opus",
            ),
            row("agent1", "build", "pass", 0, 0, rnd=2, model="opus"),
        ],
    )
    assert team(env, "tally", "--json") == 0
    t = json.loads(capsys.readouterr().out)
    a2 = t["by_tab"]["agent2"]
    assert a2["assignments"] == 4 and a2["open"] == 1 and a2["closed"] == 3
    assert a2["first_try_pass"] == 1 and a2["first_try_rate"] == 0.333
    assert a2["mean_rework_rounds"] == 1.0 and a2["defects_found_later"] == 1
    assert a2["median_minutes"] == 40.0 and a2["models"] == [
        "sonnet"
    ]  # durations 20, 60, 40
    build = t["by_step"]["build"]
    assert (
        build["assignments"] == 5
        and build["first_try_pass"] == 2
        and build["closed"] == 4
    )
    review = t["by_step"]["review"]
    assert (
        review["first_try_pass"] == 1
        and review["defects_found_later"] == 2
        and review["median_minutes"] == 30.0
    )
    assert t["rows"] == 7 and t["round"] is None

    assert team(env, "tally", "--round", "2", "--json") == 0
    t2 = json.loads(capsys.readouterr().out)
    assert t2["rows"] == 1 and list(t2["by_tab"]) == ["agent1"] and t2["round"] == "2"


def test_tally_text_output(env, capsys):
    ledger(
        env,
        [
            row("agent2", "build", "pass", model="sonnet"),
            row("agent2", "build", "fail", 1, model="sonnet"),
        ],
    )
    assert team(env, "tally") == 0
    out = capsys.readouterr().out
    assert "per tab" in out and "per step" in out
    line = next(ln for ln in out.splitlines() if ln.startswith("agent2"))
    assert line.split() == [
        "agent2",
        "sonnet",
        "2",
        "0",
        "1/2",
        "(50%)",
        "0.5",
        "0",
        "30m",
    ]


@pytest.mark.parametrize("key", ["rework_rounds", "defects_found_later"])
@pytest.mark.parametrize("bad", ["2", True, [1], {"n": 1}])
def test_tally_rejects_non_numeric_counts(env, capsys, key, bad):
    good = row("agent2", "build", "pass")
    broken = {**row("agent2", "build", "pass", start="2026-11-18T12:00:00Z"), key: bad}
    ledger(env, [good, broken])
    assert team(env, "tally") == 2
    err = capsys.readouterr().err
    assert "line 2" in err and key in err


def test_tally_null_or_absent_counts_are_zero(env, capsys):
    a = row("agent2", "build", "pass")
    b = {
        **row("agent2", "build", "pass", start="2026-11-18T12:00:00Z"),
        "rework_rounds": None,
    }
    del b["defects_found_later"]
    ledger(env, [a, b])
    assert team(env, "tally", "--json") == 0
    t = json.loads(capsys.readouterr().out)["by_tab"]["agent2"]
    assert t["first_try_pass"] == 2 and t["defects_found_later"] == 0


def test_tally_last_row_per_assignment_wins(env, capsys):
    opened = row("agent2", "build", None, end=None)
    closed = {
        **opened,
        "ended": "2026-11-18T10:45:00Z",
        "outcome": "pass",
        "rework_rounds": 1,
    }
    later = {**closed, "defects_found_later": 2}
    other = row(
        "agent2",
        "build",
        "pass",
        start="2026-11-18T13:00:00Z",
        end="2026-11-18T13:30:00Z",
    )
    ledger(env, [opened, closed, other, later])
    assert team(env, "tally", "--json") == 0
    t = json.loads(capsys.readouterr().out)
    assert t["rows"] == 2
    a2 = t["by_tab"]["agent2"]
    assert a2["assignments"] == 2 and a2["open"] == 0
    assert a2["defects_found_later"] == 2 and a2["first_try_pass"] == 1
    assert a2["median_minutes"] == 37.5  # 45 and 30
    # a different round or dataset is a different assignment
    ledger(env, [opened, {**closed, "dataset": "e"}, {**closed, "round": 2}])
    team(env, "tally", "--json")
    assert json.loads(capsys.readouterr().out)["rows"] == 3


def test_tally_empty_and_bad_ledger(env, capsys):
    ledger(env, [])
    assert team(env, "tally") == 0
    (env.run / "ledger.jsonl").write_text('{"outcome": "pass"}\nnot json\n')
    assert team(env, "tally") == 2 and "line 2" in capsys.readouterr().err
    ledger(env, [row("agent2", "build", "done")])
    assert team(env, "tally") == 2 and "outcome" in capsys.readouterr().err
    (env.run / "ledger.jsonl").unlink()
    assert team(env, "tally") == 2


# ------------------------------------------------------------------------------------------ init


def test_init_creates_the_run_from_the_templates(env, capsys):
    new = env.tmp / "rounds" / "11-18-26-a"
    assert ht.main(["init", str(new), "--roster", str(FIXTURE)]) == 0
    assert sorted(p.name for p in new.iterdir()) == [
        "README.md", "agents.json", "board.html", "board.md", "brief.md", "ledger.jsonl", "logbook.md", "report-cards.md", "team.toml",
    ]  # fmt: skip
    assert (new / "agents.json").read_bytes() == FIXTURE.read_bytes()
    assert (new / "ledger.jsonl").read_text() == ""
    assert (
        "11-18-26-a" in (new / "team.toml").read_text()
        and "{{" not in (new / "logbook.md").read_text()
    )
    assert 'merge_by = "orchestrator"' in (new / "team.toml").read_text()
    assert "## Waiting on the user" in (new / "board.md").read_text()
    # the brief names the real run folder and tool path, so non-Claude seats can run them
    brief = (new / "brief.md").read_text()
    assert f"--run {new.resolve()}" in brief and str(SCRIPTS.parent / "bin" / "team") in brief
    assert "{{" not in brief
    assert capsys.readouterr().err == ""  # team.toml names only the orchestrator
    # the new run works with the other commands
    assert ht.main(["--run", str(new), "tally"]) == 0


def test_init_refuses_to_overwrite_and_writes_nothing(env, capsys):
    new = env.tmp / "run2"
    new.mkdir()
    (new / "board.md").write_text("mine\n")
    assert ht.main(["init", str(new), "--roster", str(FIXTURE)]) == 1
    assert (new / "board.md").read_text() == "mine\n"
    assert sorted(p.name for p in new.iterdir()) == ["board.md"]
    assert "board.md" in capsys.readouterr().err
    # a second init over a finished one also refuses
    done = env.tmp / "run3"
    assert ht.main(["init", str(done), "--roster", str(FIXTURE)]) == 0
    assert ht.main(["init", str(done), "--roster", str(FIXTURE)]) == 1


def test_init_rejects_a_bad_roster(env, capsys):
    bad = env.tmp / "bad.json"
    bad.write_text("{}")
    assert ht.main(["init", str(env.tmp / "run4"), "--roster", str(bad)]) == 2
    assert not (env.tmp / "run4").exists()
    assert (
        ht.main(["init", str(env.tmp / "run4"), "--roster", str(env.tmp / "nope.json")])
        == 2
    )


# ----------------------------------------------------------------------------------------- team


def launcher_roster(env, run="11-18-26-a", name="roster.json"):
    """A launcher-style roster file with a top-level `run`."""
    data = json.loads(FIXTURE.read_text())
    if run is None:
        data.pop("run", None)
    else:
        data["run"] = run
    path = env.tmp / name
    path.write_text(json.dumps(data, indent=2))
    return path


def meet(env, roster, root=None, *extra):
    return ht.main(
        [
            "team",
            "--roster",
            str(roster),
            "--runs-root",
            str(root or env.tmp / "rounds"),
            *extra,
        ]
    )


def test_team_creates_a_new_run_from_templates(env, capsys):
    roster = launcher_roster(env)
    assert meet(env, roster) == 0
    run = env.tmp / "rounds" / "11-18-26-a"
    out = capsys.readouterr().out.splitlines()
    assert out[0] == str(run)
    assert sorted(p.name for p in run.iterdir()) == [
        "README.md", "agents.json", "board.html", "board.md", "brief.md", "ledger.jsonl", "logbook.md", "report-cards.md", "team.toml",
    ]  # fmt: skip
    assert (run / "agents.json").read_bytes() == roster.read_bytes()
    assert "11-18-26-a" in (run / "team.toml").read_text()
    assert any(ln.startswith("agent4") and "codex" in ln for ln in out)
    assert any(ln.startswith("agent1") and "idle" in ln for ln in out)


def test_team_new_roster_backs_up_the_old_and_keeps_other_files(env, capsys):
    root = env.tmp / "rounds"
    assert meet(env, launcher_roster(env), root) == 0
    run = root / "11-18-26-a"
    (run / "board.md").write_text("board in progress\n")
    (run / "logbook.md").write_text("log in progress\n")
    (run / "ledger.jsonl").write_text('{"round": 1}\n')
    toml = (run / "team.toml").read_text() + "# edited\n"
    (run / "team.toml").write_text(toml)
    old = (run / "agents.json").read_bytes()
    # a restart: same run name, new panes
    data = json.loads(FIXTURE.read_text())
    data["run"] = "11-18-26-a"
    data["agents"]["agent1"]["tmux_target"] = "%99"
    new = env.tmp / "roster2.json"
    new.write_text(json.dumps(data))
    capsys.readouterr()
    assert meet(env, new, root) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == str(run) and "%99" in out
    backups = list(run.glob("agents.*.json"))
    assert len(backups) == 1 and backups[0].read_bytes() == old
    assert (run / "agents.json").read_bytes() == new.read_bytes()
    assert (run / "board.md").read_text() == "board in progress\n"
    assert (run / "logbook.md").read_text() == "log in progress\n"
    assert (run / "ledger.jsonl").read_text() == '{"round": 1}\n'
    assert (run / "team.toml").read_text() == toml


def test_team_identical_roster_makes_no_backup(env):
    root = env.tmp / "rounds"
    roster = launcher_roster(env)
    assert meet(env, roster, root) == 0
    assert meet(env, roster, root) == 0
    assert list((root / "11-18-26-a").glob("agents.*.json")) == []


def test_team_two_changes_in_one_second_keep_both_backups(env, monkeypatch):
    monkeypatch.setattr(ht, "utc_stamp", lambda: "20261118T120000Z")
    root = env.tmp / "rounds"
    meet(env, launcher_roster(env), root)
    for i, target in enumerate(["%91", "%92"]):
        data = json.loads(FIXTURE.read_text())
        data["run"] = "11-18-26-a"
        data["agents"]["agent1"]["tmux_target"] = target
        r = env.tmp / f"r{i}.json"
        r.write_text(json.dumps(data))
        assert meet(env, r, root) == 0
    assert len(list((root / "11-18-26-a").glob("agents.*.json"))) == 2


def test_team_missing_run_exits_2(env, capsys):
    assert meet(env, launcher_roster(env, run=None)) == 2
    assert "`run`" in capsys.readouterr().err
    assert not (env.tmp / "rounds").exists()
    blank = launcher_roster(env, run="  ", name="blank.json")
    assert meet(env, blank) == 2
    dots = launcher_roster(env, run="..", name="dots.json")
    assert meet(env, dots) == 2
    assert not (env.tmp / "rounds").exists()


def test_team_run_name_is_sanitized_like_tab_names(env):
    roster = launcher_roster(env, run="../evil run:1")
    assert meet(env, roster) == 0
    assert (env.tmp / "rounds" / ".._evil_run_1" / "agents.json").exists()
    assert not (env.tmp / "evil run:1").exists()


def test_team_missing_pane_exits_1(env, capsys):
    (env.state / "missing").write_text("%27")
    assert meet(env, launcher_roster(env)) == 1
    out = capsys.readouterr().out
    assert any(ln.startswith("agent4") and "missing" in ln for ln in out.splitlines())
    # the run was still created and the path is the first line
    assert out.splitlines()[0] == str(env.tmp / "rounds" / "11-18-26-a")
    assert (env.tmp / "rounds" / "11-18-26-a" / "agents.json").exists()


def scp_calls(env):
    f = env.state / "scp.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def serve(env, remote, roster):
    """Make the fake scp serve `roster` for the remote spec `remote` (host:path)."""
    served = env.state / "scp-files.json"
    files = json.loads(served.read_text()) if served.exists() else {}
    files[remote] = str(roster)
    served.write_text(json.dumps(files))


def test_team_local_roster_is_used_without_scp(env, capsys):
    roster = launcher_roster(env)
    assert meet(env, roster) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1] == f"roster: {roster}"
    assert scp_calls(env) == []


def test_team_expands_tilde_in_a_local_roster_and_rounds_root(env, monkeypatch, capsys):
    home = env.tmp / "home"
    (home / "notes").mkdir(parents=True)
    shutil.copy(launcher_roster(env), home / "notes" / "agents.json")
    monkeypatch.setenv("HOME", str(home))
    args = ["team", "--roster", "~/notes/agents.json", "--runs-root", "~/rounds"]
    assert ht.main(args) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == str(home / "rounds" / "11-18-26-a")
    assert out[1] == f"roster: {home / 'notes' / 'agents.json'}"
    assert (home / "rounds" / "11-18-26-a" / "agents.json").exists()
    assert scp_calls(env) == []


def test_team_missing_local_path_is_fetched_from_mac_keeping_tilde(env, capsys):
    roster = launcher_roster(env)
    spec = "~/notes/CMUX-AGENTS/11-18-26-c/agents.json"
    serve(env, f"mac:{spec}", roster)
    assert meet(env, spec, None, "--remote-host", "mac") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == str(env.tmp / "rounds" / "11-18-26-a")
    assert out[1] == f"roster: mac:{spec}"
    (call,) = scp_calls(env)
    assert call[:2] == ["-q", f"mac:{spec}"] and len(call) == 3
    run = env.tmp / "rounds" / "11-18-26-a"
    assert (run / "agents.json").read_bytes() == roster.read_bytes()
    assert not Path(call[2]).exists()  # the tmpfile is gone


def test_team_expanded_home_path_is_turned_back_into_tilde(env, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(env.tmp / "server-home"))
    roster = launcher_roster(env)
    serve(env, "mac:~/notes/agents.json", roster)
    spec = str(env.tmp / "server-home" / "notes" / "agents.json")  # the shell expanded ~
    assert meet(env, spec, None, "--remote-host", "mac") == 0
    assert capsys.readouterr().out.splitlines()[1] == "roster: mac:~/notes/agents.json"
    assert [c[1] for c in scp_calls(env)] == ["mac:~/notes/agents.json"]


def test_team_absolute_path_and_remote_host_option(env, capsys):
    roster = launcher_roster(env)
    far = env.tmp / "absent" / "agents.json"  # not on this machine, so it is fetched
    serve(env, f"other:{far}", roster)
    code = ht.main(
        [
            "team",
            "--roster",
            str(far),
            "--remote-host",
            "other",
            "--runs-root",
            str(env.tmp / "rounds"),
        ]
    )
    assert code == 0
    assert capsys.readouterr().out.splitlines()[1] == f"roster: other:{far}"


def test_team_scp_failure_exits_2_with_stderr_tail(env, capsys):
    assert meet(env, "~/nope/agents.json", None, "--remote-host", "mac") == 2
    err = capsys.readouterr().err
    assert err.startswith("team: cannot fetch mac:~/nope/agents.json: ")
    assert "No such file or directory" in err
    assert not (env.tmp / "rounds").exists()


def test_team_fetched_file_that_is_not_json_exits_2(env, capsys):
    bad = env.tmp / "bad.json"
    bad.write_text("not json")
    serve(env, "mac:~/bad.json", bad)
    assert meet(env, "~/bad.json", None, "--remote-host", "mac") == 2
    assert "mac:~/bad.json is not JSON" in capsys.readouterr().err


def test_team_roster_is_required(env, capsys):
    with pytest.raises(SystemExit) as e:
        ht.main(["team", "--runs-root", str(env.tmp / "rounds")])
    assert e.value.code == 2
    assert "--roster" in capsys.readouterr().err


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_team_unreadable_local_roster_exits_2(env, capsys):
    roster = launcher_roster(env)
    roster.chmod(0)
    try:
        assert meet(env, roster) == 2
    finally:
        roster.chmod(0o600)
    assert "cannot read" in capsys.readouterr().err
    assert scp_calls(env) == []


def test_team_filesystem_errors_exit_2_not_1(env, capsys):
    roster = launcher_roster(env)
    # the run path is a file
    root = env.tmp / "rounds"
    root.mkdir()
    (root / "11-18-26-a").write_text("not a directory")
    assert meet(env, roster, root) == 2
    assert capsys.readouterr().err.startswith("team: ")
    # the rounds root is a file, so nothing can be created under it
    blocked = env.tmp / "blocked"
    blocked.write_text("a file")
    assert meet(env, roster, blocked) == 2
    assert capsys.readouterr().err.startswith("team: ")


def test_team_fills_in_missing_template_files_of_a_partial_run(env, capsys):
    root = env.tmp / "rounds"
    roster = launcher_roster(env)
    assert meet(env, roster, root) == 0
    run = root / "11-18-26-a"
    (run / "logbook.md").write_text("my log\n")
    (run / "ledger.jsonl").write_text('{"round": 1}\n')
    for name in ["board.md", "team.toml", "README.md", "report-cards.md"]:
        (run / name).unlink()
    capsys.readouterr()
    assert meet(env, roster, root) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == str(run)
    filled = sorted(ln for ln in out if ln.startswith("filled in "))
    assert filled == [
        "filled in README.md",
        "filled in board.md",
        "filled in report-cards.md",
        "filled in team.toml",
    ]
    assert "## Waiting on the user" in (run / "board.md").read_text()
    assert "11-18-26-a" in (run / "team.toml").read_text()
    assert (run / "logbook.md").read_text() == "my log\n"
    assert (run / "ledger.jsonl").read_text() == '{"round": 1}\n'
    # a complete run fills in nothing
    assert meet(env, roster, root) == 0
    assert "filled in" not in capsys.readouterr().out


def test_team_reads_the_roster_once(env, monkeypatch, capsys):
    roster = launcher_roster(env)
    first = roster.read_bytes()
    changed = json.loads(first)
    changed["run"] = "other-run"
    changed["agents"]["agent1"]["tmux_target"] = "%99"
    reads = []
    real_text, real_bytes = Path.read_text, Path.read_bytes

    def rewrite():
        reads.append(1)
        if len(reads) == 1:
            roster.write_text(json.dumps(changed))  # the launcher rewrites it

    def read_text(self, *a, **k):
        data = real_text(self, *a, **k)
        if self == roster:
            rewrite()
        return data

    def read_bytes(self):
        data = real_bytes(self)
        if self == roster:
            rewrite()
        return data

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    root = env.tmp / "rounds"
    assert meet(env, roster, root) == 0
    assert len(reads) == 1
    run = root / "11-18-26-a"
    assert (run / "agents.json").read_bytes() == first
    out = capsys.readouterr().out
    assert "%24" in out and "%99" not in out
    assert not (root / "other-run").exists()


def test_a_socket_path_is_tmux_s_and_a_name_is_tmux_l():
    # cmux local-tmux's server is a socket path; a plain tmux server is a name
    assert ht.Tmux("/tmp/sam/.cmux/local-tmux/server.sock").base[-2:] == [
        "-S",
        "/tmp/sam/.cmux/local-tmux/server.sock",
    ]
    assert ht.Tmux("default").base[-2:] == ["-L", "default"]


def with_cursor_seat(env):
    """The fixture's team plus a Cursor agent seat, agent11 on pane %34."""
    path = env.run / "agents.json"
    data = json.loads(path.read_text())
    data["agents"]["agent11"] = {
        "tab_title": "agent11", "role": "agent", "tmux_target": "%34", "cli": "cursor-agent",
        "model": "grok-4.7-high", "reasoning": "high",
        "command": "cursor-agent --yolo --trust --approve-mcps --model grok-4.7-high",
    }
    path.write_text(json.dumps(data))


@pytest.mark.parametrize(
    "text,state",
    [
        # captured live from cursor-agent 2026.11.22 in tmux
        ("out\n ⠘⠣ Running  88 tokens\n  → Add a follow-up\n", "busy"),
        ("out\n ⠰⠰ Running  121 tokens\n", "busy"),
        ("  $ sleep 25 27s\n  done\n  → Run this shell command\n  Grok 4.7 256K High · MAX\n", "idle"),
    ],
)
def test_a_cursor_seats_busy_shape(env, text, state):
    with_cursor_seat(env)
    pane(env, "%34", text)
    assert state_of(env, "agent11") == state


def test_a_cursor_seats_input_is_emptied_before_anything_is_typed(env):
    """Cursor's agent keeps the last prompt in its input: without Ctrl-U first, the message would
    be glued to the end of it. A line the team typed there is no draft."""
    with_cursor_seat(env)
    pane(env, "%34", "  done\n  → [from orchestrator] the last prompt\n")
    assert team(env, "send", "agent11", "hello") == 0
    assert [k[-1] for k in keys(env)] == ["C-u", "[from orchestrator] hello", "Enter"]
    assert team(env, "clear", "agent11") == 0
    assert [k[-1] for k in keys(env)][3:] == ["C-u", "/clear", "Enter"]


def test_other_seats_get_no_ctrl_u(env):
    pane(env, "%33", "out\n> \n")
    assert team(env, "send", "agent10", "hello") == 0
    assert "C-u" not in [k[-1] for k in keys(env)]


def test_send_when_idle_types_into_a_busy_codex_and_holds_nothing(env, capsys):
    pane(env, "%27", BUSY_BY["codex"])
    assert team(env, "send", "agent4", "approved, go on", "--when-idle") == 0
    out = capsys.readouterr().out
    assert "queued, not delivered" in out and "held" not in out
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] approved, go on", "Enter"]
    assert not (env.run / ht.WHEN_IDLE).exists()


def test_a_message_held_while_a_pane_was_busy_is_sent_by_the_minder_at_once(env, monkeypatch):
    import minder

    monkeypatch.setenv("TEAM_PAUSE", "0")  # the minder's send is a new process: no test sleep there
    pane(env, "%27", BUSY_BY["codex"])
    held = env.run / ht.WHEN_IDLE / "agent4" / "1.json"  # as an earlier version held it
    held.parent.mkdir(parents=True)
    held.write_text(json.dumps({"to": "agent4", "from": "orchestrator", "text": "approved", "log": None, "pr": None}))
    minder.deliver(env.run)
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] approved", "Enter"] and not held.exists()


def test_a_report_to_a_busy_orchestrator_that_is_not_claude_is_typed_for_its_own_queue(env, capsys, request):
    agents = json.loads((env.run / "agents.json").read_text())
    agents["agents"]["orchestrator"] |= {"cli": "agy", "command": "agy --model gemini-4-neon-high"}
    (env.run / "agents.json").write_text(json.dumps(agents))
    pane(env, "%23", BUSY_BY["agy"])
    (env.run / "locks").mkdir(exist_ok=True)
    up = (env.run / "locks" / "minder.lock").open("a")
    request.addfinalizer(up.close)
    fcntl.flock(up, fcntl.LOCK_EX | fcntl.LOCK_NB)  # a minder runs: it used to hold this report
    assert team(env, "send", "orchestrator", "plan ready T1", "--from", "agent1") == 0
    assert "queued, not delivered" in capsys.readouterr().out
    assert [k[-1] for k in keys(env)][-2:] == ["[from agent1] plan ready T1", "Enter"]
    assert not (env.run / ht.WHEN_IDLE).exists()


def test_a_report_to_a_busy_claude_orchestrator_is_queued_not_held(env, capsys):
    pane(env, "%23", BUSY)
    assert team(env, "send", "orchestrator", "plan ready T1", "--from", "agent1") == 0
    assert "held" not in capsys.readouterr().out and not (env.run / ht.WHEN_IDLE).exists()
    assert [k[-1] for k in keys(env)][-2:] == ["[from agent1] plan ready T1", "Enter"]


def test_a_message_that_went_but_was_not_logged_exits_4_and_the_minder_never_sends_it_again(env, monkeypatch, capsys):
    import minder

    def full(self, entry):
        raise OSError("disk full")

    monkeypatch.setattr(type(ht.store.store_for(env.run)), "append_message", full)
    assert team(env, "send", "agent4", "approved") == ht.UNLOGGED
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] approved", "Enter"]  # it went
    held = env.run / ht.WHEN_IDLE / "agent4" / "1.json"
    held.parent.mkdir(parents=True)
    held.write_text(json.dumps({"to": "agent4", "from": "orchestrator", "text": "x", "log": None, "pr": None}))
    went = type("R", (), {"returncode": ht.UNLOGGED, "stdout": "", "stderr": "sent, but cannot log"})
    monkeypatch.setattr(minder.subprocess, "run", lambda *a, **kw: went)
    minder.deliver(env.run)
    assert not held.exists()


def test_a_held_message_appears_only_once_written_whole(env, monkeypatch):
    def half(self, text, *a, **kw):  # the file is made, and the write fails
        self.touch()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(ht, "pane_state", lambda *a: "blocked")  # only an open prompt is held
    monkeypatch.setattr(Path, "write_text", half)
    assert team(env, "send", "agent4", "approved", "--when-idle") == 2
    assert list((env.run / ht.WHEN_IDLE).glob("*/*.json")) == []  # nothing the minder would send


def test_a_busy_agy_seat_over_cmux_is_typed_to_with_cmuxs_own_force(monkeypatch):
    calls = []
    cmux = ht.Cmux()
    ok = type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})
    monkeypatch.setattr(cmux, "run", lambda *a: calls.append(list(a)) or ok)
    monkeypatch.setattr(cmux, "capture", lambda target, n: "⣾  Reading file...\n")
    agy = ht.Agent({"tab_title": "agy1", "surface": "surface:4", "command": "agy"}, transport="cmux")
    note, problem = cmux.deliver(agy, "[from orchestrator] hi", "busy", "orchestrator", lambda s: None)
    assert note == ht.QUEUED and not problem
    assert ["send", "--surface", "surface:4", "--force", "--paste", "--", "[from orchestrator] hi"] in calls
    assert ["send-key", "--force", "--surface", "surface:4", "enter"] in calls


@pytest.mark.parametrize("starts, note", [(2, " (typed, started)"), (9, " (typed, but it still looks idle: peek to check it started)")])
def test_a_line_left_in_a_cmux_seats_box_gets_one_more_enter_never_forced(monkeypatch, starts, note):
    calls = []
    cmux = ht.Cmux()
    ok = type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})
    kept, busy = PI_BOX.format("[from orchestrator] hi"), "── ⠧ Working ───\n" + PI_BOX.format("")
    monkeypatch.setattr(cmux, "run", lambda *a: calls.append(list(a)) or ok)
    monkeypatch.setattr(cmux, "capture", lambda target, n: busy if sum(c[0] == "send-key" for c in calls) >= starts else kept)
    pi = ht.Agent({"tab_title": "pi1", "surface": "surface:4", "command": "pi"}, transport="cmux")
    assert cmux.deliver(pi, "[from orchestrator] hi", "idle", "orchestrator", lambda s: None) == (note, starts == 9)
    assert [c for c in calls if c[0] == "send-key"] == [["send-key", "--surface", "surface:4", "enter"]] * 2


def test_a_blocked_claude_pane_over_tmux_is_never_typed_into_unless_forced(env, capsys, monkeypatch):
    monkeypatch.setattr(ht, "pane_state", lambda *a: "blocked")  # tmux cannot tell; a line would answer it
    assert team(env, "send", "agent2", "hello") == 1
    assert "a prompt is open" in capsys.readouterr().err
    assert team(env, "send", "agent2", "hello", "--held") == 1  # the minder's: refused, stays held
    assert keys(env) == [] and not (env.run / ht.WHEN_IDLE).exists()
    assert team(env, "send", "agent2", "hello", "--when-idle") == 0
    assert "held for agent2, blocked" in capsys.readouterr().out and keys(env) == []
    assert len(list((env.run / ht.WHEN_IDLE).glob("*/*.json"))) == 1
    assert team(env, "send", "agent2", "hello", "--force") == 0
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] hello", "Enter"]


def test_a_busy_pi_seat_is_held_or_refused_not_typed_into(env, capsys):
    """Pi's mid-turn queueing is not shown, so it keeps the old behaviour."""
    path = env.run / "agents.json"
    data = json.loads(path.read_text())
    data["agents"]["agent12"] = {
        "tab_title": "agent12", "role": "agent", "tmux_target": "%35", "cli": "pi", "command": "pi --model x",
    }
    path.write_text(json.dumps(data))
    pane(env, "%35", "out\n── ⠧ Working ───\n> \n")
    assert team(env, "send", "agent12", "hello", "--when-idle") == 0
    assert "held for agent12, busy" in capsys.readouterr().out and keys(env) == []
    assert len(list((env.run / ht.WHEN_IDLE).glob("*/*.json"))) == 1
    assert team(env, "send", "agent12", "hello") == 1  # refused as busy
    assert team(env, "send", "agent12", "hello", "--held") == 1  # the minder's: stays held
    assert "busy" in capsys.readouterr().err and keys(env) == []
    pane(env, "%35", "out\n> \n")  # idle again: it is sent
    assert team(env, "send", "agent12", "hello", "--held") == 0
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] hello", "Enter"]


AGY_BOX = "output\n" + "─" * 40 + "\n > {}\n" + "─" * 40 + "\n ? for shortcuts\n"


def test_an_idle_agy_prompt_holding_a_draft_is_not_typed_into_and_the_message_is_held(env, capsys):
    target = ht.load_roster(env.run / "agents.json").find("agent7").target
    pane(env, target, AGY_BOX.format("you need my"))
    assert team(env, "send", "agent7", "plan ready T1", "--force") == 0
    assert "held: agent7 has a draft in its prompt" in capsys.readouterr().out
    assert keys(env) == []
    assert [json.loads(p.read_text())["text"] for p in (env.run / ht.WHEN_IDLE).glob("agent7/*.json")] == ["plan ready T1"]
    assert team(env, "send", "agent7", "plan ready T1", "--held") == 1  # the minder's: stays held
    pane(env, target, AGY_BOX.format('Try "another approach"'))  # only Claude's hint reads this way
    assert team(env, "send", "agent7", "plan ready T1", "--held") == 1


def test_an_empty_agy_prompt_is_typed_into(env):
    target = ht.load_roster(env.run / "agents.json").find("agent7").target
    pane(env, target, AGY_BOX.format(""))
    assert ht.EMPTY_AGY.search("\n".join(ht.nonblank(AGY_BOX.format(""))))
    assert team(env, "send", "agent7", "plan ready T1") == 0
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] plan ready T1", "Enter"]
    assert not (env.run / ht.WHEN_IDLE).exists()


AGY_SURVEY_SCREEN = (
    "> earlier user prompt in scrollback\n"
    "Assistant finished the task.\n"
    "How's the CLI experience so far? Help us improve:\n"
    "  [1] Good  [2] Fine  [3] Bad  [0] Skip\n"
)


def test_agy_survey_suppresses_scrollback_draft_and_quoted_survey_still_checks_prompt(env):
    roster = ht.load_roster(env.run / "agents.json")
    agent = roster.find("agent7")
    term = ht.terminal(roster)
    pane(env, agent.target, AGY_SURVEY_SCREEN)
    assert ht.drafted(term, agent) == ""
    # Survey quoted high in scrollback above a real draft box is ignored.
    quoted = AGY_SURVEY_SCREEN + "\n".join(f"line {i}" for i in range(6)) + "\n" + AGY_BOX.format("real draft")
    pane(env, agent.target, quoted)
    assert ht.drafted(term, agent) == "real draft"
    # Survey quoted immediately above a real 4-line input box (all 6 lines in screen[-6:]) is also ignored
    # so team send neither hides the draft nor types "0" into it.
    adjacent_box = "─" * 40 + "\n > real draft\n" + "─" * 40 + "\n ? for shortcuts\n"
    pane(env, agent.target, AGY_SURVEY_SCREEN + adjacent_box)
    assert not ht.survey_open(term, agent)
    assert ht.drafted(term, agent) == "real draft"
    assert team(env, "send", "agent7", "plan ready T1") == 0
    assert keys(env) == []
    assert held_texts(env, "agent7") == ["plan ready T1"]
    # Normal agy draft without survey still detects the draft.
    pane(env, agent.target, AGY_BOX.format("still typing"))
    assert ht.drafted(term, agent) == "still typing"


@pytest.mark.parametrize("argv", [
    ["--run", "R", "--seat", "agent1", "send", "agent7", "plan ready T1"],
    ["send", "agent7", "plan ready T1", "--run", "R", "--seat", "agent1"],
])
def test_send_dismisses_agy_survey_before_typing(env, capsys, argv):
    target = ht.load_roster(env.run / "agents.json").find("agent7").target
    pane(env, target, AGY_SURVEY_SCREEN)

    def clear_on_skip(_):
        if any(k[-1] == "0" for k in keys(env)):
            pane(env, target, AGY_BOX.format(""))

    resolved = [str(env.run) if a == "R" else a for a in argv]
    assert ht.main(resolved, sleep=clear_on_skip) == 0
    sent_keys = [k[-1] for k in keys(env)]
    assert sent_keys == ["0", "[from agent1] plan ready T1", "Enter"]
    assert not (env.run / ht.WHEN_IDLE).exists()


def test_send_holds_with_survey_reason_when_agy_survey_stays_open(env, capsys):
    target = ht.load_roster(env.run / "agents.json").find("agent7").target
    pane(env, target, AGY_SURVEY_SCREEN)
    assert team(env, "send", "agent7", "plan ready T1") == 0
    out = capsys.readouterr().out
    assert "survey prompt open" in out and "has a draft" not in out
    assert [k[-1] for k in keys(env)] == ["0"]
    assert held_texts(env, "agent7") == ["plan ready T1"]
    assert team(env, "send", "agent7", "plan ready T1", "--held") == 1
    err = capsys.readouterr().err
    assert "survey prompt open" in err and "draft" not in err


def test_rex_deliver_dismisses_agy_survey_and_refuses_when_stuck(monkeypatch):
    agent = ht.Agent({"tab_title": "agy1", "block": "block:0000-agy1", "command": "agy"}, transport="rex")
    rex = ht.Rex()
    screen = [AGY_SURVEY_SCREEN]
    pressed, typed = [], []
    monkeypatch.setattr(rex, "capture", lambda target, lines: screen[0])
    monkeypatch.setattr(rex, "program_state", lambda target: None)
    monkeypatch.setattr(rex, "press", lambda target, key: pressed.append(key) or True)
    monkeypatch.setattr(
        rex, "type_line",
        lambda target, line, sleep: typed.append(line) or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})(),
    )
    # Stuck survey refuses with survey prompt open without typing.
    with pytest.raises(ht.Refused, match="survey prompt open"):
        rex.deliver(agent, "[from orchestrator] hi", "idle", "orchestrator", lambda _: None)
    assert pressed == ["0"] and typed == []
    # Clearing survey on "0" proceeds to type the message.
    pressed.clear()

    def clear(_):
        if pressed:
            screen[0] = AGY_BOX.format("")

    rex.deliver(agent, "[from orchestrator] hi", "idle", "orchestrator", clear)
    assert pressed == ["0"] and typed == ["[from orchestrator] hi"]


# Captured live: codex 0.177 (its prompt row between two rules), Grok Build 2.0 and pi 1.9.
RULE = "─" * 40
CODEX_BOX = "output\n" + RULE + "\n› {}\n" + RULE + "\n  GPT-6.3-Astra high · <repo> · Ready · Full Access\n  ? for shortcuts\n"
CODEX_BUSY_BOX = "output\n  gpt-6.2-sol high · Working · <repo>\n" + RULE + "\n› {}\n" + RULE + "\n"
GROK_BOX = "out\n  ╭" + RULE + "╮\n  │ ❯ {}   │\n  ╰" + RULE + " Grok 4.7 (high) · always-approve ─╯\n"
PI_BOX = "out\n" + RULE + "\n{}\n" + RULE + "\n<repo> (main)\n0.0%/1.0M (auto)   (anthropic) claude-opus-5-6 • medium\n"


def held_texts(env, tab):
    return [json.loads(p.read_text())["text"] for p in (env.run / ht.WHEN_IDLE).glob(f"{tab}/*.json")]


def test_an_idle_codex_prompt_holding_a_draft_is_not_typed_into_and_the_message_is_held(env, capsys):
    pane(env, "%27", CODEX_BOX.format("so there is no owner profile on"))
    assert team(env, "send", "agent4", "plan ready T1", "--force") == 0
    assert "held: agent4 has a draft in its prompt" in capsys.readouterr().out
    assert keys(env) == [] and held_texts(env, "agent4") == ["plan ready T1"]
    assert team(env, "send", "agent4", "plan ready T1", "--held") == 1  # the minder's: stays held
    assert keys(env) == []


def test_a_codex_draft_of_several_lines_is_not_typed_into(env, capsys):
    pane(env, "%27", CODEX_BOX.format("\n".join(f"line {i}" for i in range(6))))  # its › row past the last 8 lines
    assert team(env, "send", "agent4", "hello") == 0
    assert "held: agent4 has a draft" in capsys.readouterr().out and keys(env) == []


def test_a_codex_prompt_showing_only_its_placeholder_is_typed_into(env):
    pane(env, "%27", CODEX_BOX.format("Ask Codex to do anything"))
    assert team(env, "send", "agent4", "plan ready T1") == 0
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] plan ready T1", "Enter"]
    assert not (env.run / ht.WHEN_IDLE).exists()


def test_a_busy_codex_over_tmux_with_a_draft_has_the_message_held(env, capsys):
    pane(env, "%27", CODEX_BUSY_BOX.format("can we start a wind-down"))
    assert team(env, "send", "agent4", "approved") == 0
    assert "held: agent4 has a draft" in capsys.readouterr().out
    assert keys(env) == [] and held_texts(env, "agent4") == ["approved"]


@pytest.mark.parametrize(
    "seat,screen",
    [
        ({"cli": "cursor-agent", "command": "cursor-agent --model grok-4.7-high"}, GROK_BOX),
        ({"cli": "pi", "command": "pi --model x"}, PI_BOX),
    ],
    ids=["cursor-agent", "pi"],
)
def test_a_cursor_or_pi_prompt_holding_a_draft_is_not_typed_into(env, capsys, seat, screen):
    path = env.run / "agents.json"
    data = json.loads(path.read_text())
    data["agents"]["agent12"] = {"tab_title": "agent12", "role": "agent", "tmux_target": "%35"} | seat
    path.write_text(json.dumps(data))
    pane(env, "%35", screen.format("half a thought"))
    assert team(env, "send", "agent12", "hello") == 0
    assert "held: agent12 has a draft" in capsys.readouterr().out and keys(env) == []
    pane(env, "%35", screen.format("\n".join(f"line {i}" for i in range(9))))  # past the last 8 lines of the screen
    assert team(env, "send", "agent12", "hello") == 0
    assert "held: agent12 has a draft" in capsys.readouterr().out and keys(env) == []
    pane(env, "%35", screen.format(""))
    assert team(env, "send", "agent12", "hello", "--held") == 0
    assert [k[-1] for k in keys(env)][-2:] == ["[from orchestrator] hello", "Enter"]


SUGGESTION = "Approved. Implement the plan."  # Cursor's agent, after a plan (captured live 2026-12-30)


@pytest.mark.parametrize(
    "argv",
    [
        ["agent11", "approved"],
        ["--force", "agent11", "approved"],
        ["agent11", "approved", "--force"],
        ["agent11", "approved", "--when-idle"],
        ["agent11", "approved", "--held"],
    ],
)
def test_a_cursor_prompt_showing_only_its_plan_suggestion_is_typed_into(env, capsys, argv):
    with_cursor_seat(env)
    pane(env, "%34", GROK_BOX.format(SUGGESTION))
    assert team(env, "send", *argv) == 0
    assert "held" not in capsys.readouterr().out
    assert [k[-1] for k in keys(env)] == ["C-u", "[from orchestrator] approved", "Enter"]


@pytest.mark.parametrize("text", ["Approved. Implement", SUGGESTION + " But skip step 2"])
def test_a_cursor_draft_that_only_resembles_the_suggestion_is_held(env, capsys, text):
    with_cursor_seat(env)
    pane(env, "%34", GROK_BOX.format(text))
    assert team(env, "send", "agent11", "approved", "--force") == 0
    assert "held: agent11 has a draft" in capsys.readouterr().out
    assert keys(env) == [] and held_texts(env, "agent11") == ["approved"]


@pytest.mark.parametrize(
    "argv",
    [
        ["--run", "R", "send", "orchestrator", "x", "--from", "minder", "--when-idle"],
        ["send", "orchestrator", "x", "--run", "R", "--from", "minder", "--when-idle"],
        ["send", "--when-idle", "orchestrator", "x", "--from", "minder", "--run", "R"],
    ],
)
def test_a_minder_line_to_a_codex_orchestrator_with_a_draft_is_held_in_every_option_order(env, capsys, argv):
    agents = json.loads((env.run / "agents.json").read_text())
    agents["agents"]["orchestrator"] |= {"cli": "codex", "command": "codex -m gpt-6.3-astra"}
    (env.run / "agents.json").write_text(json.dumps(agents))
    pane(env, "%23", CODEX_BOX.format("Read the brief and start"))
    argv = [str(env.run) if a == "R" else a for a in argv]
    assert ht.main(argv, sleep=lambda s: None) == 0
    assert "held: orchestrator has a draft" in capsys.readouterr().out
    assert keys(env) == [] and held_texts(env, "orchestrator") == ["x"]


def test_assign_refuses_a_carried_ticket_whose_spec_is_gone_before_it_clears_the_seat(env, capsys, monkeypatch):
    import board

    monkeypatch.setenv("BOARD_LIVE", "0")
    gone = env.tmp / "spec.md"  # on the earlier run's machine; its text was not kept then
    board.change(env.run, lambda _: [board.event("orchestrator", "add", "T1", title="fix the page", spec=str(gone))])
    monkeypatch.setattr(board, "ours", lambda e, run_id: e["op"] != "add")
    pane(env, "%25", IDLE)
    assert team(env, "assign", "agent2", "T1") == 1
    assert "its spec is gone" in capsys.readouterr().err
    assert keys(env) == []  # no /clear reached the pane


@pytest.mark.parametrize("bad_event", [";;", "a" * 42])
def test_check_log_reports_exact_limit_characters_and_example_and_hides_secrets(env, monkeypatch, capsys, bad_event):
    (env.run / "logbook.md").write_text("")
    assert team(env, "send", "agent1", "hi", "--log", bad_event) == 2
    err = capsys.readouterr().err
    assert "at most 41 characters" in err and "'.', ',', '_' or '-'" in err and "'plan sent'" in err
    monkeypatch.setenv("TEST_TOKEN", "secret-val-1234567890")
    with pytest.raises(ht.TeamError) as exc:
        ht.check_log(env.run, "agent1", "bad: secret-val-1234567890", "detail", None)
    assert "secret-val-1234567890" not in str(exc.value) and "[secret hidden]" in str(exc.value)


@pytest.mark.parametrize(
    "argv",
    [
        ["--run", "R", "--seat", "agent2", "send", "agent1", "hi", "--log", "a" * 41],
        ["send", "--run", "R", "--seat", "agent2", "--log", "plan sent", "agent1", "hi"],
        ["send", "agent1", "hi", "--log", "plan sent", "--run", "R", "--seat", "agent2"],
        ["--run", "R", "log", "agent2", "plan sent", "all good"],
        ["log", "agent2", "plan sent", "all good", "--run", "R"],
    ],
)
def test_log_and_send_log_accept_every_option_order(env, argv):
    (env.run / "logbook.md").write_text("")
    resolved = [str(env.run) if a == "R" else a for a in argv]
    assert ht.main(resolved, sleep=lambda s: None) == 0
    rows = (env.run / "logbook.md").read_text()
    assert "| agent2 |" in rows
