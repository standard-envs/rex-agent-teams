"""orchestra.py against a fake rex (tests/fixtures/fake_rex.py) that keeps its servers, sessions,
windows and blocks in a JSON file: create, re-run, re-add a closed tab, dry run, lineup checks,
picking the run, the seats on another host, the board page, and the roster team.py and board.py
read."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PLUGIN = SCRIPTS.parent
LINEUP = PLUGIN / "lineups" / "mac.json"
STORE_KEYS = ("store", "board_port", "board_bind")
REAL_RUN = subprocess.run  # before any test swaps it for the in-process fake
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import board  # noqa: E402
import orchestra  # noqa: E402
import rexstub  # noqa: E402
import store  # noqa: E402
import team  # noqa: E402
import teamrun  # noqa: E402

SEATS = ["orchestrator", *(f"agent{i}" for i in range(1, 11))]
PLUGIN_ARG = f"--plugin-dir {shlex.quote(str(PLUGIN))}"
CLAUDE_FN = '[ -n "$BASH_VERSION$ZSH_VERSION" ] && eval ' + shlex.quote(
    'unalias claude 2>/dev/null; function claude { case "$*" in *--plugin-dir*) command claude "$@";; '
    f'*) command claude {PLUGIN_ARG} "$@";; esac; }}') + "; "


HOOKS = PLUGIN / "hooks"


def codex_flags(workdir: Path) -> str:
    """What a Codex seat's command line carries after its program word: trust for the folder it
    starts in and for the hooks hooks/codex adds, so it asks about neither."""
    trust = f'projects={{{json.dumps(str(workdir))}={{trust_level="trusted"}}}}'
    return f"--dangerously-bypass-hook-trust -c {shlex.quote(trust)}"


def codex_line(workdir: Path) -> str:
    """A Codex seat's command as its tab runs it: started by hooks/codex, which adds the team's hooks."""
    return f"{shlex.quote(str(HOOKS / 'codex'))} codex {codex_flags(workdir)}"


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("claude", "codex", "agy", "cursor-agent", "pi"):
        (bindir / name).write_text("#!/bin/sh\nexit 0\n")
    for p in bindir.iterdir():
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
    rex = rexstub.install(monkeypatch, tmp_path / "rex")
    monkeypatch.setenv("ORCHESTRA_SETTLE", "0")
    monkeypatch.setenv("ORCHESTRA_WATCH", "0")  # no background watcher in tests
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    work = tmp_path / "work"
    work.mkdir()
    # lineups/mac.json on files: its Postgres keys belong to the tests that use a database
    mac = json.loads(LINEUP.read_text())
    mac = {k: v for k, v in mac.items() if k not in STORE_KEYS} | {"roster": str(LINEUP.parent / mac["roster"])}
    lineup = tmp_path / "mac.json"
    lineup.write_text(json.dumps(mac))
    return {"tmp": tmp_path, "rex": rex, "runs": tmp_path / "runs", "work": work, "lineup": lineup}


def up(env, *extra: str, lineup: Path | None = None) -> int:
    return orchestra.main(
        [
            "up",
            "--lineup",
            str(lineup or env["lineup"]),
            "--runs-root",
            str(env["runs"]),
            "--dir",
            str(env["work"]),
            *extra,
        ]
    )


def sessions(env) -> list[dict]:
    return rexstub.state(env["rex"])["sessions"]


def session(env) -> dict:
    (s,) = sessions(env)
    return s


def tabs(env) -> dict[str, dict]:
    """The session's seats and tabs read from the fake's state: each named pane of the team's
    window (the one with the session's label) by its block's label, any other window by its own
    label with its one block."""
    s, out = session(env), {}
    for w in s["windows"]:
        if w["label"] == s["label"]:
            named = [(b["label"], b) for b in w["blocks"] if b["label"] != "shell"]
        else:
            named = [(w["label"], w["blocks"][0])]
        out |= {name: b | {"window_id": w["window_id"]} for name, b in named}
    return out


def typed(env, tab: str) -> str:
    (line,) = tabs(env)[tab]["lines"]  # exactly one line, entered
    return line


def calls(env, *head: str) -> list[list[str]]:
    return [c for c in rexstub.calls(env["rex"]) if c[: len(head)] == list(head)]


def edit_session(env, change) -> None:
    st = rexstub.state(env["rex"])
    change(st["sessions"][0])
    rexstub.save(env["rex"], st)


def drop_pane(env, label: str) -> None:
    """Close the team window's pane labelled `label`, as a person does."""

    def close(s):
        for w in s["windows"]:
            w["blocks"] = [b for b in w["blocks"] if b["label"] != label]

    edit_session(env, close)


def replace_block_id(env, label: str, block_id: str) -> None:
    """The seat's pane closed and opened again by hand under its label: a new block."""

    def reopen(s):
        (b,) = [b for w in s["windows"] for b in w["blocks"] if b["label"] == label]
        b["block_id"] = block_id

    edit_session(env, reopen)


def clock(monkeypatch, *times):
    """Has new runs read these times, one each, and the last from then on."""
    left = [datetime.fromisoformat(t) for t in times]
    fake = SimpleNamespace(now=lambda: left.pop(0) if len(left) > 1 else left[0])
    monkeypatch.setattr(orchestra, "datetime", fake)


def test_a_new_run_is_named_after_the_lineups_team(env, capsys, monkeypatch):
    clock(monkeypatch, "2026-12-24 07:23:01")
    active = env["tmp"] / "lane-usage.run"
    monkeypatch.setenv("LANE_USAGE_RUN", str(active))
    # a lane's lineup is named after the lane, and its board's title is the run's name
    lane = env["tmp"] / "lane.json"
    lane.write_text(json.dumps(json.loads(env["lineup"].read_text()) | {"lineup": "my-lane"}))
    assert up(env, "--workspace", "my-lane", lineup=lane) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert run.name == "2026-12-24-072301-my-lane"
    assert active.read_text() == f"{run}\n"


def test_up_starts_every_seat_and_the_board_and_writes_the_roster(env, capsys):
    assert up(env) == 0
    out = capsys.readouterr().out.splitlines()
    run = Path(out[0])
    assert run.parent == env["runs"] and run.name.endswith("-mac")
    s = session(env)
    assert (s["label"], s["server"]) == ("Mac Orchestra", "")
    by = tabs(env)
    assert sorted(by) == sorted([*SEATS, "board"])
    # the team is the panes of one tab named for the session; the board is a tab of its own
    team_window, board_window = s["windows"]
    assert (team_window["label"], board_window["label"]) == ("Mac Orchestra", "board")
    assert sorted(b["label"] for b in team_window["blocks"]) == sorted(SEATS)
    assert [b["label"] for b in board_window["blocks"]] == ["shell"]
    assert all(by[t]["window_id"] == team_window["window_id"] for t in SEATS)
    assert by["board"]["window_id"] == board_window["window_id"]
    # codex starts through hooks/codex for the team's hooks, with trust right after its program word
    assert typed(env, "agent4") == (
        f"export TEAM_TRANSPORT=rex TEAM_SEAT=agent4 TEAM_RUN={run}; {codex_line(env['work'])}"
        " --dangerously-bypass-approvals-and-sandbox -c agents.enabled=false"
        " --model gpt-6.3-astra -c 'model_reasoning_effort=\"high\"'"
    )
    # a Claude seat loads this plugin's inbox hooks; other harnesses are left as written
    assert typed(env, "orchestrator").startswith(
        f"export TEAM_TRANSPORT=rex TEAM_SEAT=orchestrator TEAM_RUN={run}; {CLAUDE_FN}claude {PLUGIN_ARG} "
    )
    assert "function claude" not in typed(env, "agent4") + typed(env, "agent7")
    assert "--plugin-dir" not in typed(env, "agent7")
    assert all(by[t]["cwd"] == str(env["work"]) for t in SEATS)
    assert by["board"]["cwd"] == str(run)
    assert typed(env, "board").startswith(f"cd {run} && while :; do clear; ")
    assert "board.py --run" in typed(env, "board") and "sleep 15" in typed(env, "board")
    # no new pane or tab takes the focus, and the page opens once, in the browser
    assert calls(env, "window", "new") and calls(env, "split")
    assert all("--focus=false" in c for c in calls(env, "window", "new") + calls(env, "split"))
    assert calls(env, "open") == [["open", (run / "board.html").as_uri()]]
    roster = json.loads((run / "agents.json").read_text())
    assert roster["transport"] == "rex" and "rex_server" not in roster
    assert (roster["session"], roster["workspace"]) == (s["session_id"], "Mac Orchestra")
    assert roster["board_block"] == by["board"]["block_id"]
    assert roster["agents"]["agent10"]["block"] == by["agent10"]["block_id"]
    assert roster["agents"]["orchestrator"]["role"] == "orchestrator"
    assert "--plugin-dir" not in roster["agents"]["orchestrator"]["command"]  # the lineup's command
    parsed = team.parse_roster(roster)  # team.py reads it: harness from the command
    assert parsed.transport == "rex" and parsed.socket == ""
    assert {a.tab: a.harness for a in parsed.agents}["agent7"] == "agy"
    for name in ("lineup.json", "brief.md", "logbook.md", "team.toml", "board.md", "board.html"):
        assert (run / name).exists(), name
    assert "| agent4 | gpt-6.3-astra | free" in (run / "board.md").read_text()
    assert f"board: {(run / 'board.html').as_uri()}" in out


def test_a_claude_seat_loads_each_plugin_a_lane_put_in_TEAM_PLUGINS_ROOT_after_the_teams(tmp_path, monkeypatch):
    for name in ("b", "a"):
        (tmp_path / name).mkdir()
    (tmp_path / "a/.claude-plugin").mkdir()
    (tmp_path / "a/.claude-plugin/plugin.json").write_text("{}")
    monkeypatch.setenv("TEAM_PLUGINS_ROOT", str(tmp_path))
    assert orchestra.trust_flags("claude", []) == ["--plugin-dir", str(PLUGIN), "--plugin-dir", str(tmp_path / "a")]
    monkeypatch.delenv("TEAM_PLUGINS_ROOT")
    assert orchestra.trust_flags("claude", []) == ["--plugin-dir", str(PLUGIN)]


def test_cloud_lane_env_vars_are_isolated_by_default(tmp_path, monkeypatch):
    assert "SE_WORKFLOW_LANE" not in os.environ and "TEAM_PLUGINS_ROOT" not in os.environ
    monkeypatch.setenv("SE_WORKFLOW_LANE", "billing")
    monkeypatch.setenv("TEAM_PLUGINS_ROOT", str(tmp_path))
    assert os.environ["SE_WORKFLOW_LANE"] == "billing" and os.environ["TEAM_PLUGINS_ROOT"] == str(tmp_path)


def test_codex_trust_flags_also_keep_a_seat_off_the_shared_background_process():
    flags = orchestra.trust_flags("codex", ["/work"])
    assert "--dangerously-bypass-hook-trust" in flags
    assert "-c" in flags and 'projects={"/work"={trust_level="trusted"}}' in flags
    assert "--no-daemon" not in flags


def test_a_rerun_adds_nothing_and_a_closed_tab_comes_back(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert up(env) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == str(run)  # the live session's run is reused
    assert "nothing to add" in out and len(tabs(env)) == 12
    assert len(calls(env, "new")) == 1 and len(calls(env, "open")) == 1  # the board tab was there
    drop_pane(env, "agent7")
    assert up(env) == 0
    out = capsys.readouterr().out
    assert ", added 1)" in out and "roster changed" in out
    assert list(tabs(env)).count("agent7") == 1 and len(tabs(env)) == 12
    roster = json.loads((run / "agents.json").read_text())
    assert roster["agents"]["agent7"]["block"] == tabs(env)["agent7"]["block_id"]
    assert typed(env, "agent7").startswith("export TEAM_TRANSPORT=rex TEAM_SEAT=agent7 ")
    assert len(list(run.glob("agents.*.json"))) == 1


def test_a_tab_already_open_is_left_alone(env, capsys):
    hand = rexstub.make_session(env["rex"], "Mac Orchestra", ["orchestrator"], cwd="/elsewhere")
    assert up(env) == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    assert f"existing {hand['session_id']}, added 11)" in out  # ten agents and the board
    assert calls(env, "new") == []  # the session was there
    assert tabs(env)["orchestrator"]["lines"] == []  # nothing typed into a running tab
    roster = json.loads((run / "agents.json").read_text())
    assert roster["session"] == hand["session_id"]
    assert roster["agents"]["orchestrator"]["block"] == hand["windows"][0]["blocks"][0]["block_id"]
    assert sorted(tabs(env)) == sorted([*SEATS, "board"])


def test_dry_run_changes_nothing(env, capsys):
    assert up(env, "--dry-run") == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    assert f"session: Mac Orchestra (create) in {env['work']}" in out
    assert "  agent10: export TEAM_TRANSPORT=rex TEAM_SEAT=agent10" in out
    assert f"  board: cd {run} && while" in out and f"and {(run / 'board.html').as_uri()} opens" in out
    assert sessions(env) == []
    assert [c[0] for c in rexstub.calls(env["rex"])] == ["ls"]  # it only looked
    assert not env["runs"].exists()


def test_the_rex_command_is_TEAM_REX(env, capsys, monkeypatch):
    monkeypatch.setattr(subprocess, "run", REAL_RUN)  # the fake as its own process, as rex would be
    assert up(env, "--dry-run") == 0
    assert "(create)" in capsys.readouterr().out
    assert rexstub.calls(env["rex"]) == [["ls", "--json"]]


def test_a_new_run_takes_the_next_free_name(env, capsys, monkeypatch):
    clock(monkeypatch, "2026-12-24 07:23:01")  # both start in one second, however busy the machine
    assert up(env, "--workspace", "one") == 0
    first = Path(capsys.readouterr().out.splitlines()[0])
    assert up(env, "--workspace", "two") == 0
    second = Path(capsys.readouterr().out.splitlines()[0])
    assert second.name == first.name + "-a"
    assert [s["label"] for s in sessions(env)] == ["one", "two"]


def test_a_refused_page_is_said_and_the_url_is_printed(env, capsys):
    (env["rex"] / "open-refused").write_text("")  # the Rex app's Remote Control is off
    assert up(env) == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    url = (run / "board.html").as_uri()
    assert f"the Rex app did not open {url} (is its Remote Control on?); open it yourself" in out
    assert f"board: {url}" in out.splitlines()


def test_no_board_opens_no_tab_and_no_page(env, capsys):
    assert up(env, "--no-board") == 0
    assert sorted(tabs(env)) == sorted(SEATS) and calls(env, "open") == []
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert json.loads((run / "agents.json").read_text())["board_block"] is None


def test_two_sessions_with_the_label_are_refused(env, capsys):
    rexstub.make_session(env["rex"], "Mac Orchestra", ["a"])
    rexstub.make_session(env["rex"], "Mac Orchestra", ["b"])
    assert up(env) == 2
    assert "2 Rex sessions are labelled 'Mac Orchestra'" in capsys.readouterr().err
    assert not env["runs"].exists()


def test_a_missing_rex_is_a_clean_exit_2(env, capsys, monkeypatch):
    monkeypatch.setenv("TEAM_REX", str(env["tmp"] / "no-such-rex"))
    assert up(env) == 2
    assert "orchestra: rex not found" in capsys.readouterr().err
    assert not env["runs"].exists()


def write_lineup(env, agents: dict) -> Path:
    p = env["tmp"] / "lineup.json"
    p.write_text(json.dumps({"agents": agents}))
    return p


@pytest.mark.parametrize(
    ("agents", "message"),
    [
        (
            {"orchestrator": {"cli": "claude", "command": "codex x"}},
            "must start with its cli",
        ),
        (
            {"agent1": {"cli": "claude", "command": "claude"}},
            "needs a tab named orchestrator",
        ),
        (  # the board and the message tools know the orchestrator by its name
            {"lead": {"cli": "claude", "command": "claude", "role": "orchestrator"}},
            "needs a tab named orchestrator",
        ),
        (
            {
                "orchestrator": {"cli": "claude", "command": "claude"},
                "board": {"cli": "claude", "command": "claude"},
            },
            "cannot be a tab name",
        ),
        (
            {
                "orchestrator": {"cli": "claude", "command": "claude"},
                "slack": {"cli": "claude", "command": "claude"},  # the tab that asks the person
            },
            "'slack' cannot be a tab name",
        ),
        (
            {
                "orchestrator": {"cli": "claude", "command": "claude"},
                "shell": {"cli": "claude", "command": "claude"},  # Rex's label for a pane nobody named
            },
            "'shell' cannot be a tab name",
        ),
        (
            {"orchestrator": {"cli": "aider", "command": "aider"}},
            "not on PATH: aider",
        ),
    ],
)
def test_a_bad_lineup_is_refused_before_anything_starts(env, capsys, agents, message):
    assert up(env, lineup=write_lineup(env, agents)) == 2
    assert message in capsys.readouterr().err
    assert not env["runs"].exists() and sessions(env) == []


def test_roster_rereads_the_live_session(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    replace_block_id(env, "agent1", "block:0000-new")  # agent1's pane closed, opened again by hand
    assert orchestra.main(["roster", "--run", str(run)]) == 0
    roster = json.loads((run / "agents.json").read_text())
    assert roster["agents"]["agent1"]["block"] == "block:0000-new"
    assert f"11 tabs in {session(env)['session_id']}" in capsys.readouterr().out


def test_roster_says_when_the_session_is_gone(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    rexstub.save(env["rex"], rexstub.state(env["rex"]) | {"sessions": []})
    assert orchestra.main(["roster", "--run", str(run)]) == 2
    assert "session 'Mac Orchestra' is not open; start it with up" in capsys.readouterr().err


def test_a_session_made_again_under_its_label_finds_the_same_run(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    edit_session(env, lambda s: s.update(session_id="session:0000-again"))
    assert up(env) == 0
    assert Path(capsys.readouterr().out.splitlines()[0]) == run
    assert len(tabs(env)) == 12
    assert json.loads((run / "agents.json").read_text())["session"] == "session:0000-again"


def test_the_run_that_names_the_session_wins_over_an_older_one_with_its_label(env, capsys):
    assert up(env) == 0
    first = Path(capsys.readouterr().out.splitlines()[0])
    rexstub.save(env["rex"], rexstub.state(env["rex"]) | {"sessions": []})  # the session closed
    assert up(env) == 0
    second = Path(capsys.readouterr().out.splitlines()[0])
    assert second != first
    (first / "agents.json").touch()  # the older run, touched last, still has the label
    assert up(env) == 0
    assert Path(capsys.readouterr().out.splitlines()[0]) == second


def test_a_command_is_typed_as_written_and_a_changed_lineup_is_kept(env, capsys):
    one = {"orchestrator": {"cli": "claude", "command": "claude --add-dir ~/x"}}
    assert up(env, "--run", "r1", lineup=write_lineup(env, one)) == 0
    assert typed(env, "orchestrator").endswith(f"; claude {PLUGIN_ARG} --add-dir ~/x --name r1-orchestrator")
    two = {**one, "agent1": {"cli": "codex", "command": "codex"}}
    assert up(env, "--run", "r1", lineup=write_lineup(env, two)) == 0
    run = env["runs"] / "r1"
    assert json.loads((run / "lineup.json").read_text())["agents"] == two
    (old,) = run.glob("lineup.*.json")
    assert json.loads(old.read_text())["agents"] == one


@pytest.mark.parametrize(
    ("command", "runs"),
    [
        ("claude", f"claude {PLUGIN_ARG}"),
        ("claude --model x", f"claude {PLUGIN_ARG} --model x"),
        ("/opt/bin/claude --model x", f"/opt/bin/claude {PLUGIN_ARG} --model x"),
        ("'/opt/my tools/claude'  -p 'a b'", f"'/opt/my tools/claude' {PLUGIN_ARG}  -p 'a b'"),
        ("codex --model claude", "codex {codex} --model claude"),  # its own flags, no plugin dir
        ("claude-wrapper --x", "claude-wrapper --x"),
    ],
)
def test_only_a_claude_program_gets_the_plugin_dir(command, runs, tmp_path):
    assert orchestra.trusted({"command": command}, [str(tmp_path)]) == runs.replace(
        "{codex}", codex_flags(tmp_path)
    )


@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("args", [["--resume", "abc"], ["--model", "a b", "--resume", "abc"], ["--resume", "abc", "--model", "a b"]])
def test_a_claude_typed_later_in_a_seats_shell_loads_the_plugin(tmp_path, shell, args, alias):
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" >>\"$OUT\"; echo . >>\"$OUT\"\n")
    fake.chmod(0o755)
    line = orchestra.launch_line({"tab": "agent1", "command": "claude"}, tmp_path / "run", [])
    # the seat's Claude exits, then a person types their own, or starts the line again; their alias that names
    # another path must not keep the plugin out
    quiet = ["--norc", "-i"] if shell == "bash" else ["-f", "-i"]
    script = "\n".join(["alias claude=other" if alias else ":", line, shlex.join(["claude", *args]), line, ""])
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "OUT": str(tmp_path / "out")}
    if alias:
        (tmp_path / "other").symlink_to(fake)
    subprocess.run([shell, *quiet], input=script, env=env, capture_output=True, text=True, timeout=20, start_new_session=True)
    started, resumed, again = (tmp_path / "out").read_text().split("\n.\n")[:3]
    assert started.splitlines().count("--plugin-dir") == again.splitlines().count("--plugin-dir") == 1
    assert resumed.splitlines() == ["--plugin-dir", str(PLUGIN), *args]


@pytest.mark.parametrize("shell", ["dash", "fish"])
def test_a_shell_that_cannot_read_the_function_still_starts_its_seat(tmp_path, shell):
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    (tmp_path / "claude").write_text("#!/bin/sh\necho \"$TEAM_SEAT $*\" >\"$OUT\"\n")
    (tmp_path / "claude").chmod(0o755)
    line = orchestra.launch_line({"tab": "agent1", "command": "claude"}, tmp_path / "run", [])
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "OUT": str(tmp_path / "out"), "HOME": str(tmp_path)}
    subprocess.run([shell], input=line + "\n", env=env, capture_output=True, text=True, timeout=20, start_new_session=True)
    assert (tmp_path / "out").read_text().startswith(f"agent1 --plugin-dir {PLUGIN}")


def test_the_launch_line_quotes_the_tab_and_run(tmp_path):
    seat = {"tab": "agent1", "command": "codex"}
    line = orchestra.launch_line(seat, tmp_path / "a run", [str(tmp_path)])
    assert line == (
        f"export TEAM_TRANSPORT=rex TEAM_SEAT=agent1 TEAM_RUN={shlex.quote(str(tmp_path / 'a run'))};"
        f" {codex_line(tmp_path)}"
    )


def test_a_workflow_lane_launch_line_also_names_its_run_seat_and_lane(tmp_path, monkeypatch):
    monkeypatch.setenv("SE_WORKFLOW_LANE", "billing")
    seat = {"tab": "agent1", "command": "codex"}
    line = orchestra.launch_line(seat, tmp_path / "a run", [str(tmp_path)])
    run = shlex.quote(str(tmp_path / "a run"))
    assert line == (
        f"export TEAM_TRANSPORT=rex TEAM_SEAT=agent1 TEAM_RUN={run} SE_WORKFLOW_RUN='a run'"
        f" SE_WORKFLOW_SEAT=agent1 SE_WORKFLOW_LANE=billing; {codex_line(tmp_path)}"
    )


def roster_lineup(env, change, **extra) -> Path:
    """The tests' mac lineup on a copy of its roster, with `change` applied to the copy."""
    mac = json.loads(env["lineup"].read_text())
    roster = json.loads(Path(mac["roster"]).read_text())
    change(roster)
    (env["tmp"] / "roster.json").write_text(json.dumps(roster))
    path = env["tmp"] / "mac-changed.json"
    path.write_text(json.dumps(mac | {"roster": "roster.json"} | extra))
    return path


def test_a_running_tab_keeps_its_model_so_a_changed_one_is_refused(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    changed = roster_lineup(env, lambda r: r["seats"][2].update(model="claude-sonnet-5-6"))
    before = (run / "agents.json").read_text()
    assert up(env, lineup=changed) == 2
    assert "agent3 runs 'claude-haiku-5-5 (xhigh)'" in capsys.readouterr().err
    assert (run / "agents.json").read_text() == before


def test_the_rosters_reasoning_is_what_runs(env, capsys):
    def pick(r):
        r["orchestrator"]["reasoning"] = "medium"
        r["seats"][0]["reasoning"] = "high"  # opus
        r["seats"][3]["reasoning"] = "low"  # sol, on codex
        r["seats"][6]["reasoning"] = "low"  # helium, on agy: the effort is in the model name

    assert up(env, lineup=roster_lineup(env, pick)) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert "--model claude-opus-5-6 --effort medium" in typed(env, "orchestrator")
    assert typed(env, "agent1").endswith(f"--model claude-opus-5-6 --effort high --name {run.name}-agent1")
    assert typed(env, "agent4").endswith("--model gpt-6.3-astra -c 'model_reasoning_effort=\"low\"'")
    assert typed(env, "agent7").endswith(f"--model gemini-helium-low --add-dir {HOOKS}/antigravity")
    roster = json.loads((run / "agents.json").read_text())["agents"]
    assert (roster["agent1"]["reasoning"], roster["agent7"]["model"]) == (
        "high",
        "gemini-helium-low",
    )
    launched = (run / "lineup.json").read_text()  # the run keeps what ran, nothing to fill
    assert "{model}" not in launched and "{reasoning}" not in launched


def test_a_running_tabs_reasoning_change_is_refused_and_named(env, capsys):
    assert up(env) == 0
    capsys.readouterr()
    changed = roster_lineup(env, lambda r: r["seats"][0].update(reasoning="xhigh"))
    assert up(env, lineup=changed) == 2
    err = capsys.readouterr().err
    assert "agent1 runs 'claude-opus-5-6 (high)', the lineup asks for 'claude-opus-5-6 (xhigh)'" in err


def test_a_tab_whose_command_disagreed_with_its_reasoning_is_refused_by_its_command(env, capsys):
    # a run launched before {reasoning} was filled in: its record says high, its command xhigh
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    record = json.loads((run / "agents.json").read_text())
    ran = record["agents"]["agent1"]["command"]
    assert "--effort high" in ran
    record["agents"]["agent1"] |= {"reasoning": "high", "command": ran.replace("high", "xhigh")}
    (run / "agents.json").write_text(json.dumps(record))
    changed = roster_lineup(env, lambda r: r["seats"][0].update(reasoning="high"))
    assert up(env, lineup=changed) == 2
    err = capsys.readouterr().err
    assert f"agent1 runs {ran.replace('high', 'xhigh')!r}, the lineup asks for {ran!r}" in err


@pytest.mark.parametrize(
    ("seat", "needs"),
    [
        ({"command": "claude --model claude-opus-5-6 --effort {reasoning}"}, "{model} in its command"),
        ({"command": "claude --model {model} --effort xhigh"}, "{reasoning} in its command or model"),
    ],
)
def test_a_roster_command_that_spells_out_its_model_or_effort_is_refused(env, capsys, seat, needs):
    assert up(env, lineup=roster_lineup(env, lambda r: r["seats"][0].update(seat))) == 2
    err = capsys.readouterr().err
    assert "roster.json: opus needs " + needs in err
    assert not env["runs"].exists()


def test_a_lineup_with_its_own_agents_must_use_the_placeholders_too(env, capsys):
    agents = {
        "orchestrator": {
            "cli": "claude",
            "model": "claude-fable-5-2",
            "reasoning": "high",
            "command": "claude --model claude-fable-5-2 --effort high",
        }
    }
    assert up(env, lineup=write_lineup(env, agents)) == 2
    assert "orchestrator needs {model} in its command" in capsys.readouterr().err


# ------------------------------------------------------- another machine: its Rex server, over ssh

# The fake ssh runs the "remote" command here: the host goes to ssh.log, the rest to /bin/sh.
FAKE_SSH = '#!/bin/sh\necho "$1" >> "$FAKE_SSH_LOG"\nshift\nexec /bin/sh -c "$1"\n'


@pytest.fixture
def ssh_env(env, monkeypatch):
    fake = env["tmp"] / "bin" / "ssh"
    fake.write_text(FAKE_SSH)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("ORCHESTRA_SSH", str(fake))
    monkeypatch.setenv("ORCHESTRA_REMOTE_SHELL", "/bin/sh -c")
    monkeypatch.setenv("ORCHESTRA_REMOTE_PYTHON", sys.executable)
    monkeypatch.setenv("FAKE_SSH_LOG", str(env["tmp"] / "ssh.log"))
    return env


def lanes_lineup(env, **extra) -> Path:
    """A lineup in the issue-lanes shape: its host, label, own brief and a path for it."""
    tdir = env["tmp"] / "lanes-templates"
    tdir.mkdir(exist_ok=True)
    (tdir / "brief.md").write_text(
        "Lane brief, run {{run}}: PR {{pr_round}}, B {{board}}\n"
    )
    data = {
        "workspace": "Studio Lanes",
        "ssh": "studio",
        "templates": "lanes-templates",
        "paths": {"pr_round": "tools/pr_round.py"},
        "agents": {
            "orchestrator": {
                "cli": "claude",
                "model": "claude-opus-5-6",
                "command": "claude --model {model}",
            },
            "lane1": {
                "cli": "claude",
                "model": "claude-sonnet-5-6",
                "command": "claude --model {model}",
            },
        },
        **extra,
    }
    path = env["tmp"] / "lanes.json"
    path.write_text(json.dumps(data))
    return path


def test_ssh_up_puts_the_seats_and_the_run_folder_on_the_other_machine(ssh_env, capsys):
    env = ssh_env
    assert up(env, lineup=lanes_lineup(env)) == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    assert run.parent == env["runs"] and run.name.endswith("-studio")  # never this Mac's name
    s = session(env)
    assert (s["label"], s["server"]) == ("Studio Lanes", "studio")
    # every Rex call went to the host's server, and nothing opened in this Mac's browser
    assert all(c[:2] == ["-S", "studio"] for c in rexstub.calls(env["rex"]))
    assert not [c for c in rexstub.calls(env["rex"]) if "open" in c[2:3]]
    by = tabs(env)
    assert list(by) == ["orchestrator", "lane1", "board"]
    assert typed(env, "lane1") == (
        f"export TEAM_TRANSPORT=rex TEAM_SEAT=lane1 TEAM_RUN={run}; {CLAUDE_FN}claude {PLUGIN_ARG} --model claude-sonnet-5-6"
        f" --name {run.name}-lane1"
    )
    assert by["lane1"]["cwd"] == str(env["work"]) and by["orchestrator"]["cwd"] == str(env["work"])
    assert by["board"]["cwd"] == str(run)
    assert "board.py" in typed(env, "board") and "sleep 15" in typed(env, "board")
    roster = json.loads((run / "agents.json").read_text())
    assert (roster["transport"], roster["rex_server"]) == ("rex", "studio")
    assert roster["agents"]["lane1"]["block"] == by["lane1"]["block_id"]
    assert team.parse_roster(roster).socket == "studio"  # team.py calls rex -S studio
    assert f"board: tab board on studio ({by['board']['block_id']})" in out
    assert (run / "brief.md").read_text() == (
        f"Lane brief, run {run.name}: PR {env['tmp'] / 'tools' / 'pr_round.py'},"
        f" B {SCRIPTS.parent / 'bin' / 'board'}\n"
    )  # the lineup's own brief, its path filled
    assert (run / "logbook.md").exists() and (run / "board.md").exists()
    # files, files --write, save-roster before any line is typed and after: all on the host
    assert (env["tmp"] / "ssh.log").read_text().split() == ["studio"] * 4


def test_ssh_up_takes_hook_files_and_trusted_folders_from_the_other_machine(ssh_env, capsys, monkeypatch):
    env = ssh_env
    monkeypatch.setattr(orchestra, "trust_folders", lambda workdir: ["/only-on-this-mac"])
    monkeypatch.setattr(orchestra, "write_hook_files", lambda workdir, clis: [])
    theirs = env["work"] / ".grok" / "hooks" / "agent-team.json"
    theirs.parent.mkdir(parents=True)
    theirs.write_text("{}\n")
    agents = {
        "orchestrator": {"cli": "claude", "command": "claude"},
        "agent1": {"cli": "codex", "command": "codex"},
        "agent2": {"cli": "agy", "command": "agy"},
        "agent3": {"cli": "cursor-agent", "command": "cursor-agent"},
    }
    assert up(env, lineup=lanes_lineup(env, agents=agents)) == 0
    assert f"{theirs} is not this team's" in capsys.readouterr().out and theirs.read_text() == "{}\n"
    assert typed(env, "agent1").endswith(f"; {codex_line(env['work'])}")
    assert str(env["work"]) in typed(env, "agent2") and "/only-on-this-mac" not in typed(env, "agent2")


def test_ssh_dry_run_says_what_would_start_and_changes_nothing(ssh_env, capsys):
    env = ssh_env
    assert up(env, "--dry-run", lineup=lanes_lineup(env)) == 0
    out = capsys.readouterr().out
    assert f"session: Studio Lanes (create) in {env['work']} on studio" in out
    assert "  lane1: export TEAM_TRANSPORT=rex TEAM_SEAT=lane1 " in out and "  board: cd " in out
    assert sessions(env) == []
    assert not env["runs"].exists()


def test_ssh_rerun_adds_only_what_is_missing(ssh_env, capsys):
    env = ssh_env
    lineup = lanes_lineup(env)
    assert up(env, lineup=lineup) == 0
    assert up(env, lineup=lineup) == 0
    assert "nothing to add" in capsys.readouterr().out
    assert len(tabs(env)) == 3
    assert len(calls(env, "-S", "studio", "new")) == 1


def test_a_session_on_this_mac_is_not_the_hosts(ssh_env, capsys):
    env = ssh_env
    rexstub.make_session(env["rex"], "Studio Lanes", ["orchestrator"])  # local, same label
    assert up(env, lineup=lanes_lineup(env)) == 0
    on_host = [s for s in sessions(env) if s["server"] == "studio"]
    assert len(on_host) == 1 and len(sessions(env)) == 2


def test_ssh_up_says_when_the_other_machine_has_no_plugins_checkout(
    ssh_env, capsys, monkeypatch
):
    env = ssh_env
    missing = env["tmp"] / "bin" / "ssh-missing"
    missing.write_text("#!/bin/sh\nexit 97\n")
    missing.chmod(missing.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("ORCHESTRA_SSH", str(missing))
    assert up(env, lineup=lanes_lineup(env)) == 2
    assert "keep the plugins checkout at the same path" in capsys.readouterr().err
    assert sessions(env) == []


def test_lineup_paths_must_be_names_to_strings(env, capsys):
    assert up(env, lineup=lanes_lineup(env, paths={"a b": "x"})) == 2
    assert "`paths` must map names to path strings" in capsys.readouterr().err


def test_ssh_up_reads_past_a_login_shell_banner(ssh_env, capsys, monkeypatch):
    env = ssh_env
    chatty = env["tmp"] / "bin" / "ssh-chatty"
    chatty.write_text(
        FAKE_SSH.replace("shift\n", 'shift\necho "Random theme loaded"\n')
    )
    chatty.chmod(chatty.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("ORCHESTRA_SSH", str(chatty))
    assert up(env, lineup=lanes_lineup(env)) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert json.loads((run / "agents.json").read_text())["rex_server"] == "studio"


def test_a_cli_missing_from_the_hosts_login_path_only_warns(ssh_env, capsys):
    env = ssh_env
    lineup = lanes_lineup(env)
    data = json.loads(lineup.read_text())
    data["agents"]["lane1"] = {"cli": "kiro", "command": "kiro --model k"}
    lineup.write_text(json.dumps(data))
    assert up(env, lineup=lineup) == 0  # its tab's interactive shell may still find it
    assert "not on studio's login PATH: kiro" in capsys.readouterr().err
    assert "lane1" in tabs(env)


def test_a_relative_dir_goes_to_the_host_as_an_absolute_path(
    ssh_env, capsys, monkeypatch
):
    env = ssh_env
    monkeypatch.chdir(env["tmp"])
    argv = ["up", "--lineup", str(lanes_lineup(env)), "--runs-root", "runs"]
    assert orchestra.main([*argv, "--dir", "work"]) == 0
    out = capsys.readouterr().out
    assert f"in {env['work']}" in out and str(env["runs"]) in out.splitlines()[0]
    assert tabs(env)["lane1"]["cwd"] == str(env["work"])


def test_the_remote_python_may_be_a_command_with_arguments(
    ssh_env, capsys, monkeypatch
):
    env = ssh_env
    monkeypatch.setenv("ORCHESTRA_REMOTE_PYTHON", f"{sys.executable} -X utf8")
    assert up(env, "--dry-run", lineup=lanes_lineup(env)) == 0
    board_line = [ln for ln in capsys.readouterr().out.splitlines() if "  board: " in ln]
    assert f"{sys.executable} -X utf8 " in board_line[0]


def test_roster_rereads_a_session_on_another_host(ssh_env, capsys):
    env = ssh_env
    assert up(env, lineup=lanes_lineup(env)) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    replace_block_id(env, "lane1", "block:0000-new")
    assert orchestra.main(["roster", "--run", str(run)]) == 0
    roster = json.loads((run / "agents.json").read_text())
    assert roster["agents"]["lane1"]["block"] == "block:0000-new"
    assert roster["rex_server"] == "studio"
    assert all(c[:2] == ["-S", "studio"] for c in rexstub.calls(env["rex"]))


# ------------------------------------------------------------------------ a Postgres record (store)


@pytest.fixture
def pg_env(pg_psql, pg_dsn, env, monkeypatch):  # the database is made before env narrows PATH
    """env with the tests' mac lineup naming a database, no board server, and the board lock in tmp."""
    monkeypatch.setenv("AGENT_TEAM_PSQL", pg_psql)  # env left psql off PATH
    path = env["tmp"] / "mac-pg.json"
    path.write_text(json.dumps(json.loads(env["lineup"].read_text()) | {"store": pg_dsn}))
    monkeypatch.setenv("ORCHESTRA_BOARD_SERVER", "0")
    monkeypatch.setattr(teamrun, "STATE", env["tmp"] / "state")
    return env | {"pg": path, "dsn": pg_dsn}


def close_sessions(env) -> None:
    rexstub.save(env["rex"], rexstub.state(env["rex"]) | {"sessions": []})


def test_a_store_lineup_starts_a_postgres_run(pg_env, capsys):
    env = pg_env
    assert up(env, lineup=env["pg"]) == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    assert run.parent == env["runs"] and run.name.endswith("-mac")
    for name in ("store.json", "lineup.json", "msgs", "brief.md", "team.toml"):
        assert (run / name).exists(), name
    for name in ("tickets.jsonl", "logbook.md", "ledger.jsonl", "agents.json", "board.html", "board.md"):
        assert not (run / name).exists(), name
    assert json.loads((run / "store.json").read_text())["lock"] == str(env["tmp"] / "state" / "mac" / "board.lock")
    roster = store.store_for(run).roster_data()
    assert list(roster["agents"]) == SEATS
    assert (roster["session"], roster["workspace"]) == (session(env)["session_id"], "Mac Orchestra")
    assert calls(env, "open") == [["open", "http://127.0.0.1:8897/"]]
    assert "board: http://127.0.0.1:8897/" in out.splitlines() and "imported" not in out
    assert store.run_ids(env["dsn"]) == {run.name}


def test_a_postgres_dry_run_changes_nothing(pg_env, capsys):
    env = pg_env
    assert up(env, "--dry-run", lineup=env["pg"]) == 0
    out = capsys.readouterr().out
    assert "record: new Postgres run\n" in out
    assert "and http://127.0.0.1:8897/ opens in the browser" in out
    assert store.run_ids(env["dsn"]) == set()
    assert not env["runs"].exists() or not any(env["runs"].iterdir())


def test_slack_gets_a_tab_of_its_own_that_is_no_seat(pg_env, capsys, monkeypatch):
    env = pg_env
    monkeypatch.setenv("TEAM_SLACK_TOKEN", "xoxb-S3CRET")
    assert up(env, "--dry-run", lineup=env["pg"]) == 0
    assert "slack.py --run" not in capsys.readouterr().out  # nobody to mention, whose answers alone count
    monkeypatch.setenv("TEAM_SLACK_USER", "U1")
    assert up(env, "--dry-run", lineup=env["pg"]) == 0
    assert "  slack: " in capsys.readouterr().out
    for _ in range(2):  # an up later finds it open
        assert up(env, lineup=env["pg"]) == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    assert [w["label"] for w in session(env)["windows"]] == ["Mac Orchestra", "board", "slack"]
    assert typed(env, "slack").endswith(f"/scripts/slack.py --run {run}") and "S3CRET" not in out + typed(env, "slack")
    monkeypatch.setenv("BOARD_LIVE", "1")
    assert sorted(board.live_tabs(run)) == sorted(SEATS) == sorted(store.store_for(run).roster_data()["agents"])
    # a run on files keeps no comments, so an answer would have nowhere to go
    close_sessions(env)
    assert up(env, "--workspace", "files") == 0
    assert "slack" not in tabs(env)


def test_a_store_lineup_tops_up_a_file_run_on_files(pg_env, capsys):
    env = pg_env
    assert up(env) == 0  # a run on files, still open
    run = Path(capsys.readouterr().out.splitlines()[0])
    drop_pane(env, "agent7")
    assert up(env, lineup=env["pg"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == str(run) and ", added 1)" in out
    roster = json.loads((run / "agents.json").read_text())
    assert roster["agents"]["agent7"]["block"] == tabs(env)["agent7"]["block_id"]
    assert not (run / "store.json").exists() and "http://" not in out
    assert store.run_ids(env["dsn"]) == set()


def test_a_postgres_run_is_topped_up_not_restarted(pg_env, capsys):
    env = pg_env
    assert up(env, lineup=env["pg"]) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert up(env, lineup=env["pg"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == str(run) and "nothing to add" in out
    assert len(tabs(env)) == 12 and store.run_ids(env["dsn"]) == {run.name}


def test_a_session_made_again_finds_its_postgres_run_by_label(pg_env, capsys):
    env = pg_env
    assert up(env, lineup=env["pg"]) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    older = env["runs"] / "11-20-26-mac"  # a file run of the same label, touched last
    older.mkdir()
    (older / "agents.json").write_text(json.dumps(
        {"session": "session:0000-old", "workspace": "Mac Orchestra", "agents": {}}))
    edit_session(env, lambda s: s.update(session_id="session:0000-again"))
    assert up(env, lineup=env["pg"]) == 0
    assert Path(capsys.readouterr().out.splitlines()[0]) == run
    assert store.store_for(run).roster_data()["session"] == "session:0000-again"
    assert json.loads((older / "agents.json").read_text())["session"] == "session:0000-old"


def test_a_file_run_naming_the_live_session_does_not_take_it_from_postgres(pg_env, capsys):
    env = pg_env
    assert up(env, lineup=env["pg"]) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    older = env["runs"] / "11-20-26-mac"  # a file roster that names the same session
    older.mkdir()
    (older / "agents.json").write_text(json.dumps(
        {"session": session(env)["session_id"], "workspace": "Mac Orchestra", "agents": {}}))
    assert up(env, lineup=env["pg"]) == 0
    assert Path(capsys.readouterr().out.splitlines()[0]) == run
    assert json.loads((older / "agents.json").read_text())["agents"] == {}


def test_the_postgres_run_that_names_the_session_wins_over_an_older_one(pg_env, capsys):
    env = pg_env
    assert up(env, lineup=env["pg"]) == 0
    first = Path(capsys.readouterr().out.splitlines()[0])
    close_sessions(env)
    assert up(env, lineup=env["pg"]) == 0
    second = Path(capsys.readouterr().out.splitlines()[0])
    assert second != first
    assert up(env, lineup=env["pg"]) == 0  # both runs recorded the label; only one, its id
    assert Path(capsys.readouterr().out.splitlines()[0]) == second


def test_a_held_board_port_stops_up_before_the_new_run(pg_env, capsys, monkeypatch):
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    import threading

    env = pg_env
    other = ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)  # not a board
    threading.Thread(target=other.serve_forever, daemon=True).start()
    port = other.server_address[1]
    held = env["tmp"] / "mac-pg-held.json"
    held.write_text(json.dumps(json.loads(env["pg"].read_text()) | {"board_port": port}))
    monkeypatch.setenv("ORCHESTRA_BOARD_SERVER", "1")
    try:
        assert up(env, lineup=held) == 2
    finally:
        other.shutdown()
        other.server_close()
    assert f"port {port} is taken" in capsys.readouterr().err
    assert store.run_ids(env["dsn"]) == set()  # no half-made run
    assert not env["runs"].exists() or not any(env["runs"].iterdir())
    assert sessions(env) == []  # and no tab was opened
    monkeypatch.setenv("ORCHESTRA_BOARD_SERVER", "0")
    assert up(env, lineup=env["pg"]) == 0  # the port freed: the run starts
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert store.run_ids(env["dsn"]) == {run.name}


def test_a_running_postgres_tab_keeps_its_model(pg_env, capsys):
    env = pg_env
    assert up(env, lineup=env["pg"]) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    before = store.store_for(run).roster_data()
    changed = roster_lineup(env, lambda r: r["seats"][2].update(model="claude-sonnet-5-6"), store=env["dsn"])
    assert up(env, lineup=changed) == 2
    assert "agent3 runs 'claude-haiku-5-5 (xhigh)'" in capsys.readouterr().err
    assert store.store_for(run).roster_data() == before


def test_a_new_postgres_run_skips_a_name_already_in_runs(pg_env, capsys, monkeypatch):
    env = pg_env
    clock(monkeypatch, "2026-12-24 07:23:01")
    name = "2026-12-24-072301-mac"
    store.new_run(env["tmp"] / "elsewhere" / name, env["dsn"], "mac", name, env["tmp"] / "mac.lock")
    assert up(env, lineup=env["pg"]) == 0
    assert Path(capsys.readouterr().out.splitlines()[0]).name == name + "-a"


def test_a_new_run_in_an_open_session_says_its_tabs_keep_their_old_run(pg_env, capsys):
    env = pg_env
    assert up(env) == 0  # seats started on a file run
    # the session was made again under its label (a new id): only the file run names that label,
    # and a store lineup never picks an older file run by label
    edit_session(env, lambda s: s.update(session_id="session:0000-again"))
    assert up(env, lineup=env["pg"]) == 0
    got = capsys.readouterr()
    assert "nothing to add" in got.out
    assert "11 tabs of Mac Orchestra were started for another run" in got.err


def test_ssh_with_a_store_lineup_stays_on_files(ssh_env, capsys):
    env = ssh_env
    assert up(env, lineup=lanes_lineup(env, store="postgresql:///rex_agent_team")) == 0
    got = capsys.readouterr()
    run = Path(got.out.splitlines()[0])
    assert run.name.endswith("-studio") and (run / "agents.json").exists()
    assert not (run / "store.json").exists()
    assert "note: studio keeps its run in files; the store is this Mac's database" in got.err


def test_roster_rereads_a_postgres_run(pg_env, capsys):
    env = pg_env
    assert up(env, lineup=env["pg"]) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    replace_block_id(env, "agent1", "block:0000-new")
    assert orchestra.main(["roster", "--run", str(run)]) == 0
    assert store.store_for(run).roster_data()["agents"]["agent1"]["block"] == "block:0000-new"
    assert "11 tabs" in capsys.readouterr().out and not (run / "agents.json").exists()


def test_a_missing_database_says_how_to_make_it(env, tmp_path, capsys):
    lineup = tmp_path / "mac-nodb.json"
    lineup.write_text(json.dumps(json.loads(env["lineup"].read_text()) | {"store": "postgresql:///rex_agent_team"}))
    assert up(env, lineup=lineup) == 2
    assert "launch/mac --setup-db" in capsys.readouterr().err
    assert not env["runs"].exists()


def test_mac_lineup_names_the_local_store():
    opts = orchestra.lineup_options(LINEUP, LINEUP.read_bytes())
    assert (opts["store"], opts["board_port"], opts["board_bind"]) == ("postgresql:///rex_agent_team", 8897, "127.0.0.1")
    assert opts["team"] == "mac" and opts["workspace"] == "Mac Orchestra"


def test_a_lane_started_twice_in_a_day_has_two_run_names(tmp_path, monkeypatch):
    # each start is a new machine: no earlier run's folder or database is there to make the name differ
    clock(monkeypatch, "2026-12-24 07:23:01", "2026-12-24 16:05:40")
    names = [orchestra.pick_run(tmp_path / machine, None, None, "general").name for machine in ("first", "second")]
    assert names == ["2026-12-24-072301-general", "2026-12-24-160540-general"]


def test_a_time_with_every_letter_suffix_taken_goes_on_to_two_letters(tmp_path, monkeypatch):
    clock(monkeypatch, "2026-12-24 07:23:01")
    stem = "2026-12-24-072301-mac"
    taken = {stem, *(f"{stem}-{c}" for c in "abcdefghijklmnopqrstuvwxyz")}
    assert orchestra.pick_run(tmp_path, None, None, "mac", taken=taken) == tmp_path / f"{stem}-aa"


def test_a_seat_the_lineup_dropped_keeps_its_entry_while_its_pane_is_open(env, capsys):
    lead = {"orchestrator": {"cli": "claude", "command": "claude"}}
    extra = {"cli": "codex", "model": "m1", "command": "codex --model {model}"}
    assert up(env, "--run", "r1", lineup=write_lineup(env, {**lead, "agent1": extra})) == 0
    run = env["runs"] / "r1"
    was = json.loads((run / "agents.json").read_text())["agents"]["agent1"]
    assert was["model"] == "m1"
    assert up(env, "--run", "r1", lineup=write_lineup(env, lead)) == 0
    assert json.loads((run / "agents.json").read_text())["agents"]["agent1"] == was
    assert orchestra.main(["roster", "--run", str(run)]) == 0
    assert json.loads((run / "agents.json").read_text())["agents"]["agent1"] == was


def test_a_run_is_found_by_label_only_on_its_own_machine(tmp_path):
    for age, (name, server) in enumerate([("here", {}), ("there", {"rex_server": "studio"})]):
        (tmp_path / name).mkdir()
        path = tmp_path / name / "agents.json"
        path.write_text(json.dumps({"session": f"session:{name}", "workspace": "Mac Orchestra", **server}))
        os.utime(path, (1000 - age, 1000 - age))  # `here` is the newer one
    remade = {"session_id": "session:new", "label": "Mac Orchestra"}
    assert orchestra.pick_run(tmp_path, None, remade, "studio", server="studio").name == "there"
    os.utime(tmp_path / "there" / "agents.json", (2000, 2000))
    assert orchestra.pick_run(tmp_path, None, remade).name == "here"


def test_ssh_files_picks_the_hosts_own_run_by_label(ssh_env, capsys):
    env = ssh_env
    lineup = lanes_lineup(env)
    assert up(env, "--run", "theirs", lineup=lineup) == 0
    (env["runs"] / "ours").mkdir()
    ours = {"session": "session:ours", "workspace": "Studio Lanes", "agents": {}}
    (env["runs"] / "ours" / "agents.json").write_text(json.dumps(ours))
    os.utime(env["runs"] / "theirs" / "agents.json", (1000, 1000))
    edit_session(env, lambda s: s.update(session_id="session:remade"))
    capsys.readouterr()
    assert up(env, "--dry-run", lineup=lineup) == 0
    assert capsys.readouterr().out.splitlines()[0] == str(env["runs"] / "theirs")


def test_ssh_up_records_a_new_session_before_any_line_is_typed(ssh_env, monkeypatch):
    env = ssh_env
    on_record = []
    real = orchestra.rexcli.type_line

    def typed_line(*args):
        (roster,) = env["runs"].glob("*/agents.json")
        on_record.append(json.loads(roster.read_text())["session"])
        return real(*args)

    monkeypatch.setattr(orchestra.rexcli, "type_line", typed_line)
    assert up(env, lineup=lanes_lineup(env)) == 0
    assert on_record == [session(env)["session_id"]] * 3


@pytest.mark.parametrize(("team_repo", "passed"), [(None, []), ("o/r", ["--repo", "o/r"])])
def test_ssh_up_passes_this_macs_team_repo_to_the_hosts_pr_queue(ssh_env, monkeypatch, team_repo, passed):
    env = ssh_env
    said = env["tmp"] / "said.log"
    fake = env["tmp"] / "bin" / "ssh"  # the fake ssh, also keeping each command it was given
    fake.write_text(f'#!/bin/sh\necho "$1" >> "$FAKE_SSH_LOG"\nshift\nprintf "%s\\n" "$1" >> {shlex.quote(str(said))}\nexec /bin/sh -c "$1"\n')
    if team_repo:
        monkeypatch.setenv("TEAM_REPO", team_repo)
    else:
        monkeypatch.delenv("TEAM_REPO", raising=False)
    assert up(env, lineup=lanes_lineup(env)) == 0
    # each is `SHELL -c '<command>'`: the words of the command inside
    saves = [shlex.split(shlex.split(x)[-1]) for x in said.read_text().splitlines() if "save-roster" in x]
    assert len(saves) == 2  # before any line is typed, and after
    for words in saves:
        assert words[words.index("save-roster") + 3 :][:2] == passed


@pytest.mark.parametrize(("repo", "watched_repo"), [([], None), (["--repo", "o/r"], "o/r")])
def test_save_roster_starts_the_watchers_where_the_seats_run(env, monkeypatch, repo, watched_repo):
    run = env["runs"] / "r1"
    run.mkdir(parents=True)
    watched = []
    monkeypatch.setattr(orchestra, "start_watch", lambda run, repo=None: watched.append((run, repo)))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"transport": "rex", "agents": {}})))
    assert orchestra.main(["save-roster", "--run", str(run), *repo]) == 0
    assert watched == [(run.resolve(), watched_repo)]  # the PR queue's repo, as up --ssh passes it


@pytest.mark.parametrize("repo", ["{home}/My Projects/rex", "~/My Projects/rex"])
def test_the_servers_script_runs_from_a_path_with_a_space(tmp_path, monkeypatch, repo):
    script = tmp_path / "My Projects/rex/plugins/rex-agent-team/server/rex-start-agents"
    script.parent.mkdir(parents=True)
    script.write_text('#!/bin/sh\necho "ran $1"\n')
    script.chmod(0o755)
    lineup = tmp_path / "server.json"
    lineup.write_text(json.dumps({"host_repo": repo.format(home=tmp_path)}))
    monkeypatch.setenv("AGENT_TEAM_SERVER_LINEUP", str(lineup))
    monkeypatch.setenv("HOME", str(tmp_path))
    path = PLUGIN / "server" / "rex-server-orchestra"
    loader = importlib.machinery.SourceFileLoader("rex_server_orchestra", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    monkeypatch.setattr(module, "run", lambda argv, *_: subprocess.check_output(["/bin/sh", "-c", argv[-1]], text=True))
    assert module.server_script("rex-start-agents", "--names") == "ran --names\n"


def test_a_seat_name_may_be_any_length(env, capsys):
    long = "reviewer-of-the-database-migrations-and-their-indexes"
    agents = {t: {"cli": "claude", "command": "claude"} for t in ("orchestrator", long)}
    assert up(env, "--run", "r1", lineup=write_lineup(env, agents)) == 0
    assert long in tabs(env)
    assert orchestra.board.main(["--run", str(env["runs"] / "r1"), "--seat", long, "add", "first"]) == 0


@pytest.mark.parametrize("where", ["files", "ssh", "postgres"])
def test_an_open_session_is_not_taken_for_another_run(request, capsys, where):
    env = request.getfixturevalue({"files": "env", "ssh": "ssh_env", "postgres": "pg_env"}[where])
    lineup = {"files": lambda: env["lineup"], "ssh": lambda: lanes_lineup(env), "postgres": lambda: env["pg"]}[where]()
    assert up(env, "--run", "first", lineup=lineup) == 0
    before = tabs(env)
    capsys.readouterr()
    assert up(env, "--run", "second", lineup=lineup) == 2
    assert "is open for run first" in capsys.readouterr().err
    assert tabs(env) == before and not (env["runs"] / "second").exists()
    assert up(env, "--run", "first", lineup=lineup) == 0


@pytest.mark.parametrize("where", ["here", "ssh"])
def test_a_seat_whose_pane_was_renamed_by_hand_is_not_started_again(request, capsys, where):
    env = request.getfixturevalue("env" if where == "here" else "ssh_env")
    lineup = env["lineup"] if where == "here" else lanes_lineup(env)
    seat = "agent1" if where == "here" else "lane1"
    assert up(env, lineup=lineup) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    block = tabs(env)[seat]["block_id"]

    def rename(s):
        (b,) = [b for w in s["windows"] for b in w["blocks"] if b["label"] == seat]
        b["label"] = "my-worker"

    edit_session(env, rename)
    assert up(env, lineup=lineup) == 0
    assert "nothing to add" in capsys.readouterr().out and seat not in tabs(env)
    for _ in range(2):
        entry = json.loads((run / "agents.json").read_text())["agents"]
        assert entry[seat]["block"] == block and "my-worker" not in entry
        assert orchestra.main(["roster", "--run", str(run)]) == 0


def test_a_grok_hook_file_an_earlier_launcher_wrote_is_written_again(tmp_path):
    path = tmp_path / ".grok" / "hooks" / "agent-team.json"
    path.parent.mkdir(parents=True)
    for plugin in (PLUGIN, Path("/a b/cache/rex-agent-teams/rex-agent-team/0.10.0")):  # this copy, or another version's
        guard = f"python3 {shlex.quote(str(plugin / 'hooks/team_guard.py'))}"
        old = {"hooks": {"PreToolUse": [{"matcher": "Bash|Task", "hooks": [{"type": "command", "command": guard, "timeout": 30, "failClosed": True}]}]}}  # fmt: skip
        path.write_text(json.dumps(old, indent=2) + "\n")  # the guard alone, as the release before wrote it
        assert orchestra.write_hook_files(tmp_path, ["cursor-agent"]) == []
        assert sorted(json.loads(path.read_text())["hooks"]) == ["PostToolUse", "PreToolUse", "SessionStart", "Stop", "StopFailure", "UserPromptSubmit"]
    mine = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": f"{PLUGIN}/hooks/run team_guard.py"}, {"type": "command", "command": "./lint.sh"}]}]}}  # fmt: skip
    upstream = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "/x/agent-team/hooks/team_stop.py"}]}]}}
    broken = f'{{"hooks": {{"Stop": [{{"hooks": [{{"command": "{PLUGIN}/hooks/run team_stop.py"}}'  # cut off
    extended = json.loads(path.read_text())  # ours, with a hook of their own on the same line
    extended["hooks"]["SessionStart"][0]["hooks"][0]["command"] += " && ./my-hook.sh"
    for theirs in (json.dumps(mine), json.dumps(extended), "{}\n", json.dumps(upstream), broken):
        path.write_text(theirs)  # their own hook beside ours or after it, none, another plugin's, not JSON
        assert "is not this team's" in orchestra.write_hook_files(tmp_path, ["cursor-agent"])[0]
        assert path.read_text() == theirs


def test_a_helper_started_from_a_seats_pane_is_no_seat_and_in_no_pane(tmp_path, monkeypatch):
    """The minder, started from a seat's pane, sent as that pane and was refused every message to that seat."""
    got = {}
    monkeypatch.delenv("ORCHESTRA_WATCH", raising=False)
    for k in ("TEAM_SEAT", "TEAM_RUN", "REX_BLOCK", "CMUX_TUI_TERMINAL_ID"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setattr(orchestra.subprocess, "Popen", lambda argv, **kw: got.update(kw["env"]))
    orchestra.in_background(tmp_path, "minder", "minder.py", "--run", str(tmp_path))
    assert got and not {"TEAM_SEAT", "TEAM_RUN", "REX_BLOCK", "CMUX_TUI_TERMINAL_ID"} & set(got)
