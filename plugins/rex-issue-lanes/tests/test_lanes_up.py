"""lanes_up.py on this Mac: one Rex session `<prefix>lanes` with a window per seat, the launch line
typed into each new shell, and a roster that T send reads over Rex. Every `rex` call goes to a
fake pointed to by $TEAM_REX; nothing here reaches a real Rex server."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
AGENT_TEAM = PLUGIN.parent / "rex-agent-team"
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(AGENT_TEAM / "scripts"))
import lanes_up
import team

# A Rex server per host ("" is this Mac's), kept in one JSON file. `new` makes a session with one
# shell window; `window new` adds one; a window holds terminal blocks (a window with none is
# listed with no layers); closing a session's last window ends the session. Every call is logged.
FAKE_REX = r"""#!{python}
import json, os, sys
from pathlib import Path

path = Path(os.environ["FAKE_STATE"])
full = json.loads(path.read_text()) if path.exists() else {}
argv = sys.argv[1:]
host = ""
if argv[:1] == ["-S"]:
    host, argv = argv[1], argv[2:]
st = full.setdefault(host, {"sessions": [], "blocks": {}, "n": 0, "log": []})
st["log"].append(argv)


def uid(kind):
    st["n"] += 1
    return "%s:%s%d" % (kind, host or "local", st["n"])


def arg(flag):
    return argv[argv.index(flag) + 1]


def session(sid):
    found = [s for s in st["sessions"] if s["id"] == sid]
    if not found:
        sys.stderr.write("no such session\n")
        sys.exit(1)
    return found[0]


def shell(cwd):
    block = uid("block")
    st["blocks"][block] = {"cwd": cwd, "typed": "", "entered": False}
    return block


out = None
if argv[:2] == ["ls", "--json"]:
    out = {"sessions": [{"session_id": s["id"], "label": s["label"]} for s in st["sessions"]]}
elif argv[:2] == ["session", "inspect"]:
    s = session(argv[2])
    windows = []
    for w in s["windows"]:
        blocks = [{"block_id": b, "creator_name": "com.superlogical.terminal"} for b in w["blocks"]]
        windows.append({"window_id": w["id"], "label": w["label"],
                        "layers": [{"blocks": blocks}] if blocks else []})
    out = {"session_id": s["id"], "label": s["label"], "windows": windows}
elif argv[:1] == ["new"]:
    block, wid = shell(arg("-c")), uid("window")
    sid = uid("session")
    st["sessions"].append({"id": sid, "label": argv[1],
                           "windows": [{"id": wid, "label": arg("--window"), "blocks": [block]}]})
    out = {"session_id": sid, "initial_windows": [{"window_id": wid, "block_ids": [block]}]}
elif argv[:2] == ["window", "new"]:
    assert "--focus=false" in argv and "--" not in argv, argv  # a shell, never a command
    block, wid = shell(arg("-c")), uid("window")
    session(arg("-s"))["windows"].append({"id": wid, "label": argv[2], "blocks": [block]})
    out = {"window_id": wid, "block_ids": [block]}
elif argv[:2] == ["window", "close"]:
    s = session(arg("-s"))
    s["windows"] = [w for w in s["windows"] if w["id"] != argv[-1]]
    st.setdefault("closed", []).append(argv[-1])
    if not s["windows"]:
        st["sessions"].remove(s)
elif argv[:1] == ["kill"]:
    st["sessions"] = [s for s in st["sessions"] if s["id"] != argv[1]]
    st.setdefault("killed", []).append(argv[1])
elif argv[:1] == ["send"]:
    assert arg("-s") == arg("-b"), argv  # a block id names its own session
    st["blocks"][arg("-b")]["typed"] += argv[argv.index("--") + 1]
elif argv[:1] == ["send-key"]:
    st["blocks"][arg("-b")]["entered"] = argv[-1] == "enter"
elif argv[:1] == ["open"]:
    st.setdefault("opened", []).append(argv[1])
else:
    sys.exit(3)
path.write_text(json.dumps(full))
if out is not None:
    print(json.dumps(out))
"""

# `ssh -G mac1` prints the resolved config; lanes_up asks it for the board page's host name
FAKE_SSH = r"""#!{python}
import os, sys
assert sys.argv[1] == "-G", sys.argv
print("user me\nhostname " + os.environ["FAKE_SSH_HOSTNAME"] + "\nport 22")
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, src in (("rex", FAKE_REX), ("ssh", FAKE_SSH)):
        (bindir / name).write_text(src.replace("{python}", sys.executable))
    for cli in ("claude", "codex", "agy", "cursor-agent", "pi"):
        (bindir / cli).write_text("#!/bin/sh\nexit 0\n")
    for p in bindir.iterdir():
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("TEAM_REX", str(bindir / "rex"))
    monkeypatch.setenv("LANES_HOST", "MacBookPro")
    monkeypatch.setenv("ORCHESTRA_WATCH", "0")  # no background watcher in tests
    monkeypatch.setenv("BOARD_LIVE", "0")
    monkeypatch.setenv("FAKE_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("TEAM_PAUSE", "0")  # between a typed line and its Enter
    monkeypatch.setenv("LANES_PAUSE", "0")  # for new shells to start
    monkeypatch.setenv("LANES_BOARD_WAIT", "0")  # no waiting for the board page
    monkeypatch.setenv("LANES_TAILSCALE", str(bindir / "no-tailscale"))  # no tailnet
    monkeypatch.delenv("REX_BLOCK", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    small = tmp_path / "small.json"
    small.write_text(json.dumps(SMALL_LINEUP))
    env = {"tmp": tmp_path, "work": work, "runs": tmp_path / "runs", "small": small, "store": None}
    read = lanes_up.orchestra.lineup_options  # on files, unless the test sets a store
    monkeypatch.setattr(
        lanes_up.orchestra, "lineup_options", lambda *a: {**read(*a), "store": env["store"]}
    )
    return env


@pytest.fixture
def on_pg(pg_dsn, pg_psql, env, monkeypatch):
    """The lanes' lineup with a Postgres store."""
    monkeypatch.setenv("AGENT_TEAM_PSQL", pg_psql)
    monkeypatch.setattr(lanes_up.orchestra.teamrun, "STATE", env["tmp"] / "state")
    env["store"] = pg_dsn
    return env


def up(env, *extra: str) -> int:
    """lanes_up on the small lineup (the lanes' own, with FULL, has 13 seats: ~40 stub calls)
    unless the test names a lineup."""
    lineup = [] if "--lineup" in extra else ["--lineup", str(env["small"])]
    return lanes_up.main(
        ["--dir", str(env["work"]), "--runs-root", str(env["runs"]), *lineup, *extra]
    )


def state(env, host: str = "") -> dict:
    path = env["tmp"] / "state.json"
    full = json.loads(path.read_text()) if path.exists() else {}
    return full.get(host) or {"sessions": [], "blocks": {}, "n": 0, "log": []}


def save(env, host: str, st: dict) -> None:
    path = env["tmp"] / "state.json"
    full = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps({**full, host: st}))


def session_of(env, label: str = "lanes", host: str = "") -> dict | None:
    return next((s for s in state(env, host)["sessions"] if s["label"] == label), None)


def seats(env, label: str = "lanes", host: str = "") -> dict[str, dict]:
    """tab -> the seat's block record (cwd, typed, entered) plus its id, in window order."""
    st, s = state(env, host), session_of(env, label, host)
    return {
        w["label"]: {**st["blocks"][w["blocks"][0]], "block": w["blocks"][0]}
        for w in (s["windows"] if s else [])
        if w["blocks"]
    }


def tabs(env, label: str = "lanes", host: str = "") -> list[str]:
    s = session_of(env, label, host)
    return [w["label"] for w in s["windows"]] if s else []


def calls(env, host: str = "") -> list[list[str]]:
    return state(env, host)["log"]


def hand_started(
    env, names: list[str], label: str = "lanes", host: str = "", empty: list[str] = ()
) -> None:
    """Seats the user started by hand: windows labelled after them, nothing typed by us. `empty`
    are windows that hold no terminal."""
    st = state(env, host)
    windows = []
    for t in [*names, *empty]:
        st["n"] += 1
        wid, block = f"window:h{st['n']}", f"block:h{st['n']}"
        if t in names:
            st["blocks"][block] = {"cwd": "~", "typed": "", "entered": True}
        windows.append({"id": wid, "label": t, "blocks": [block] if t in names else []})
    st["sessions"].append({"id": f"session:h-{label}", "label": label, "windows": windows})
    save(env, host, st)


FULL = PLUGIN / "lineups" / "lanes.json"  # the lanes' own lineup: 13 windows with the board
FULL_SEATS = ["orchestrator", *(f"lane{n}" for n in range(1, 11)), "watch"]
FULL_ALL = [*FULL_SEATS, "board"]
FULL_CLAUDE = ["orchestrator", "lane1", "lane2", "lane3", "watch"]
USE_FULL = ["--lineup", str(FULL)]

# A lineup of the same shape with fewer seats, so most tests make a handful of stub calls
CLAUDE_CMD = "claude --dangerously-skip-permissions --teammate-mode in-process --model {model} --effort {reasoning}"
CODEX_CMD = "codex --dangerously-bypass-approvals-and-sandbox --model {model} -c 'model_reasoning_effort=\"{reasoning}\"'"
SMALL_LINEUP = {
    "lineup": "small",
    "workspace": "Issue Lanes",
    "templates": str(PLUGIN / "templates" / "lanes"),
    "paths": {"pr_round": str(PLUGIN / "scripts" / "pr_round.py")},
    "agents": {
        "orchestrator": {"cli": "claude", "model": "claude-opus-5-5", "reasoning": "high",
                         "model_window": "opus", "command": CLAUDE_CMD},
        "lane1": {"cli": "claude", "model": "claude-sonnet-5-5", "reasoning": "xhigh",
                  "model_window": "sonnet", "command": CLAUDE_CMD},
        "lane2": {"cli": "codex", "model": "gpt-6.2-sol", "reasoning": "high",
                  "model_window": "sol", "command": CODEX_CMD},
        "watch": {"cli": "claude", "model": "claude-haiku-5-5", "reasoning": "xhigh",
                  "model_window": "haiku", "command": CLAUDE_CMD},
    },
}
SEATS = ["orchestrator", "lane1", "lane2", "watch"]
ALL = [*SEATS, "board"]
CLAUDE = ["orchestrator", "lane1", "watch"]


def first_line(capsys) -> str:
    return capsys.readouterr().out.splitlines()[0]


def test_the_lanes_lineup_is_one_window_per_seat_in_one_session_and_no_blank_window(
    env, capsys
):
    assert up(env, *USE_FULL) == 0
    out = capsys.readouterr().out
    assert "session 'lanes' (Issue Lanes): started 13, 0 were running" in out
    assert tabs(env) == FULL_ALL  # the first window is the orchestrator's, not a blank one
    assert [s["label"] for s in state(env)["sessions"]] == ["lanes"]
    run = Path(out.splitlines()[0])
    typed = seats(env)
    for tab in FULL_SEATS:  # claude seats load the plugin, none of the others do
        assert ("--plugin-dir" in typed[tab]["typed"]) == (tab in FULL_CLAUDE)
    roster = json.loads((run / "agents.json").read_text())
    assert list(roster["agents"]) == FULL_SEATS
    assert roster["agents"]["lane10"]["model"] == "deepseek-flash"


def test_one_window_per_seat_and_the_session_is_made_by_the_first(env, capsys):
    assert up(env) == 0
    assert "session 'lanes' (Issue Lanes): started 5, 0 were running" in capsys.readouterr().out
    assert tabs(env) == ALL
    first = [c for c in calls(env) if c[0] in ("new", "window")]
    assert [c[0] for c in first] == ["new", *["window"] * (len(ALL) - 1)]
    assert first[0][first[0].index("--window") + 1] == "orchestrator"


def test_every_lineup_started_here_keeps_its_record_in_postgres():
    for lineup in (lanes_up.LINEUP, TRIAGE):
        assert json.loads(lineup.read_text())["store"] == "postgresql:///rex_agent_team"


def unchanged(env) -> dict:
    """The fake Rex's sessions and what was killed: what a refused --fresh must leave as it was."""
    st = state(env)
    return {"sessions": st["sessions"], "killed": st.get("killed", [])}


def test_a_run_with_a_store_keeps_its_record_in_postgres(on_pg, capsys):
    assert up(on_pg) == 0
    run = Path(first_line(capsys))
    st = lanes_up.store.store_for(run)
    assert (st.pg, st.team, st.run_id) == (True, "small", run.name)
    assert list(st.roster_data()["agents"]) == SEATS
    assert st.roster_data()["session"] == session_of(on_pg)["id"]
    assert (run / "brief.md").exists()
    assert not (run / "agents.json").exists() and not (run / "board.html").exists()
    assert up(on_pg) == 0  # again: the same run, found by its session
    assert Path(first_line(capsys)) == run
    save(on_pg, "", {**state(on_pg), "sessions": []})  # the session ends: found by its title
    assert up(on_pg) == 0
    assert Path(first_line(capsys)) == run
    assert up(on_pg, "--fresh") == 0  # a new one
    newest = Path(first_line(capsys))
    assert newest != run
    before = unchanged(on_pg)
    elsewhere = ("--runs-root", str(on_pg["tmp"] / "elsewhere"))
    assert up(on_pg, *elsewhere) == 2  # its seats run on another run, which keeps them
    assert "--fresh" in capsys.readouterr().err and unchanged(on_pg) == before
    assert lanes_up.store.store_for(newest).roster_data()["agents"]
    assert up(on_pg, *elsewhere, "--fresh") == 0  # another root, its own run
    assert Path(first_line(capsys)).parent == on_pg["tmp"] / "elsewhere"


@pytest.mark.parametrize("recorded", [["there"], ["here", "there"]])  # another root's run; it and this one
def test_seats_on_a_run_under_another_root_stay_off_a_run_of_this_one(env, capsys, monkeypatch, recorded):
    assert up(env) == 0  # the seats run, on a run of this root
    here = Path(first_line(capsys))
    roster = (here / "agents.json").read_text()
    on_files = lanes_up.store.store_for

    class OnRecord:  # the run's own record, read as a database run's
        pg = True

        def __init__(self, run):
            self.files = on_files(run)

        def __getattr__(self, name):
            return getattr(self.files, name)

    env["store"] = "postgresql:///lanes"  # a lineup with a store; nothing reaches it
    there = env["tmp"] / "elsewhere" / "r1"
    runs = {"here": here, "there": there}
    monkeypatch.setattr(lanes_up.orchestra, "session_runs", lambda root, sid, dsn, team: [runs[r] for r in recorded])
    monkeypatch.setattr(lanes_up.store, "run_for_lanes", lambda *a: here)  # this root's run of these lanes
    monkeypatch.setattr(lanes_up.store, "run_ids", lambda dsn: {here.name, there.name})
    monkeypatch.setattr(lanes_up.store, "store_for", OnRecord)
    before = unchanged(env)
    assert up(env) == 2  # the session's seats may be on `there`, under another root
    assert "seats are running on another run" in capsys.readouterr().err
    assert unchanged(env) == before and (here / "agents.json").read_text() == roster


def test_its_seats_started_by_hand_are_on_record_there_too(on_pg, capsys):
    hand_started(on_pg, ALL)
    assert up(on_pg, "--roster") == 0
    run = Path(first_line(capsys))
    assert list(lanes_up.store.store_for(run).roster_data()["agents"]) == SEATS


def test_two_teams_share_a_database(on_pg, capsys):
    triage_env(on_pg)
    runs = []
    for extra in ([], ["--lineup", str(TRIAGE), "--runs-root", str(on_pg["tmp"] / "other")]):
        assert up(on_pg, *extra) == 0
        runs.append(Path(first_line(capsys)))
    assert [lanes_up.store.store_for(r).team for r in runs] == ["small", "alert-triage"]
    assert runs[0].name != runs[1].name  # a run's name is its key in the database


def test_it_serves_the_live_board(on_pg, capsys, monkeypatch):
    assert up(on_pg) == 0  # without a tailnet, to this Mac
    assert "board page: http://127.0.0.1:8899/\n" in capsys.readouterr().out
    assert "--bind 127.0.0.1 --port 8899 " in seats(on_pg)["board"]["typed"]
    tailnet(on_pg, monkeypatch, "8899")
    assert up(on_pg, "--fresh") == 0
    out = capsys.readouterr().out
    assert "board page from any Mac on the tailnet: http://127.0.0.1:8899/\n" in out
    typed = seats(on_pg)["board"]["typed"]
    assert "http.server" not in typed
    assert f"BOARD_TAILSCALE={on_pg['tmp'] / 'bin' / 'tailscale-fake'} " in typed
    assert f"board_server.py --run {out.splitlines()[0]} " in typed


def test_a_run_on_files_is_not_taken_up_by_a_lineup_with_a_store(on_pg, capsys):
    (on_pg["runs"] / "old").mkdir(parents=True)
    roster = {"lanes_workspace": "Issue Lanes", "lanes_session": "lanes"}
    (on_pg["runs"] / "old" / "agents.json").write_text(json.dumps(roster))
    for named in (["--run", "old"], [], ["--roster"]):  # its seats still write there
        assert up(on_pg, *named) == 2
        assert "old keeps its record in files" in capsys.readouterr().err


def test_a_database_that_does_not_answer_starts_nothing(on_pg, capsys):
    on_pg["store"] = "postgresql:///rex_agent_team"  # the tests' guard: no server there
    assert up(on_pg) == 2
    assert "setup-db" in capsys.readouterr().err
    assert not state(on_pg)["sessions"]


def test_fresh_ends_no_seat_when_the_database_will_not_take_the_run(on_pg, capsys):
    assert up(on_pg, "--run", "first") == 0
    before = unchanged(on_pg)
    (on_pg["runs"] / "first").rename(on_pg["tmp"] / "moved")  # its row stays
    assert up(on_pg, "--fresh", "--run", "first") == 2
    assert "already in the database" in capsys.readouterr().err
    on_pg["store"] = "postgresql:///rex_agent_team"  # and one that doesn't answer
    assert up(on_pg, "--fresh") == 2
    (on_pg["tmp"] / "moved").rename(on_pg["runs"] / "first")
    assert up(on_pg, "--fresh", "--run", "first") == 2  # its own run, which needs it too
    assert unchanged(on_pg) == before


def test_fresh_ends_no_seat_when_the_database_reads_but_will_not_write(on_pg, capsys, monkeypatch):
    assert up(on_pg) == 0
    before = unchanged(on_pg)

    def refused(*_a, **_k):
        raise lanes_up.store.pg.PgError("permission denied for table runs")

    monkeypatch.setattr(lanes_up.store, "new_run", refused)
    assert up(on_pg, "--fresh") == 2
    assert "permission denied" in capsys.readouterr().err
    assert unchanged(on_pg) == before


def test_the_launch_line_is_typed_into_each_new_shell(env, capsys):
    assert up(env) == 0
    run = Path(first_line(capsys))
    assert run.parent == env["runs"] and run.name.endswith("-macbookpro")
    got = seats(env)
    assert list(got) == ALL
    for tab in SEATS:
        assert got[tab]["cwd"] == str(env["work"]) and got[tab]["entered"]
        assert got[tab]["typed"].startswith(
            f"export TEAM_TRANSPORT=rex TEAM_SEAT={tab} TEAM_RUN={run}; "
        )
    assert "board.py" in got["board"]["typed"]
    assert "TEAM_SEAT" not in got["board"]["typed"]  # the board window is no seat
    assert (run / "brief.md").read_text().startswith(f"# Lane brief, run {run.name}")


def test_a_claude_seat_loads_the_agent_team_plugin_and_no_other_seat_does(env, capsys):
    assert up(env) == 0
    capsys.readouterr()
    got = seats(env)
    plugin = f"--plugin-dir {AGENT_TEAM}"
    for tab in SEATS:
        line = got[tab]["typed"]
        if tab in CLAUDE:  # right after the program word
            assert f"; claude {plugin} --dangerously-skip-permissions" in line
        else:
            assert "--plugin-dir" not in line


def test_every_seat_starts_with_the_teams_hooks_and_its_files_stay_out_of_git(env):
    subprocess.run(["git", "init", "-q", str(env["work"])], check=True)
    agy = {"cli": "agy", "model": "neon", "reasoning": "high", "model_window": "neon",
           "command": "agy --model {model} --effort {reasoning}"}
    pi = {"cli": "pi", "model": "deepseek-flash", "reasoning": "max", "model_window": "deepseek",
          "command": "pi --model deepseek/{model} --thinking {reasoning}"}
    grok = {"cli": "cursor-agent", "model": "grok-4.7-{reasoning}", "reasoning": "high", "model_window": "grok",
            "command": "cursor-agent --yolo --model {model}"}
    lineup = {**SMALL_LINEUP, "agents": {**SMALL_LINEUP["agents"], "lane3": agy, "lane4": pi, "lane5": grok}}
    env["small"].write_text(json.dumps(lineup))
    assert up(env) == 0
    hooks, typed = AGENT_TEAM / "hooks", {t: s["typed"] for t, s in seats(env).items()}
    assert f"; {hooks}/codex codex " in typed["lane2"]  # Codex, started by the script that adds them
    assert typed["lane3"].endswith(f" --add-dir {hooks}/antigravity")  # Antigravity, the folder they are in
    assert str(hooks / "antigravity") in typed["lane3"].split("--settings ", 1)[1]  # and trusted
    assert f"; pi -e {hooks}/pi.ts " in typed["lane4"]  # Pi, its extension, before its arguments
    written = json.loads((env["work"] / ".grok/hooks/agent-team.json").read_text())["hooks"]  # Grok
    assert sorted(written) == ["PostToolUse", "PreToolUse", "SessionStart", "Stop", "StopFailure", "UserPromptSubmit"]
    assert "team_guard.py" in written["PreToolUse"][0]["hooks"][0]["command"]
    assert not (env["work"] / ".agents").exists()
    status = ["git", "-C", str(env["work"]), "status", "--porcelain"]
    assert subprocess.run(status, capture_output=True, text=True, check=True).stdout == ""


def test_two_lineups_of_one_title_keep_their_own_runs(env, capsys):
    assert up(env) == 0
    first = Path(first_line(capsys))
    other = env["tmp"] / "other.json"
    other.write_text(json.dumps({**SMALL_LINEUP, "sessions": "b-", "board_port": 8898}))
    assert up(env, "--lineup", str(other)) == 0
    second = Path(first_line(capsys))
    assert first != second
    for run, label in ((first, "lanes"), (second, "b-lanes")):
        assert json.loads((run / "agents.json").read_text())["session"] == session_of(env, label)["id"]
    save(env, "", {**state(env), "sessions": []})  # every session ends: each lineup picks up its own run
    assert up(env) == 0
    assert Path(first_line(capsys)) == first


def test_a_run_of_another_name_is_refused_while_the_session_is_open(env, capsys):
    assert up(env, "--run", "first") == 0
    for how in ([], ["--roster"]):
        assert up(env, "--run", "second", *how) == 2
        assert "session 'lanes' is open for run first" in capsys.readouterr().err
    assert not (env["runs"] / "second").exists()
    assert up(env, "--run", "second", "--fresh", "--dry-run") == 0  # it ends the session first


def test_the_board_places_a_seat_by_what_it_was_started_with(env, capsys):
    rungs = {"XHIGH": ["sol"], "HIGH": ["sol"]}
    agents = SMALL_LINEUP["agents"]
    started = {**agents, "lane2": {**agents["lane2"], "reasoning": "medium"}}
    env["small"].write_text(json.dumps({**SMALL_LINEUP, "rungs": rungs, "agents": started}))
    assert up(env) == 0
    run = Path(first_line(capsys))
    changed = {**agents, "lane2": {**agents["lane2"], "reasoning": "xhigh"}}
    env["small"].write_text(json.dumps({**SMALL_LINEUP, "rungs": rungs, "agents": changed}))
    assert up(env, "--roster") == 0  # lane2 is still running at medium
    assert lanes_up.orchestra.board.seat_rung(run, "lane2") == "HIGH"


def test_the_roster_lets_t_send_reach_each_seat_by_its_block(env, capsys):
    assert up(env) == 0
    run = Path(first_line(capsys))
    roster = json.loads((run / "agents.json").read_text())
    assert roster["transport"] == "rex" and roster["session"] == session_of(env)["id"]
    assert "rex_server" not in roster  # the seats run on this Mac's own server
    assert list(roster["agents"]) == SEATS  # the board window is no seat
    got = seats(env)
    assert all(roster["agents"][t]["block"] == got[t]["block"] for t in SEATS)
    lane2 = roster["agents"]["lane2"]
    assert (lane2["tab_title"], lane2["role"]) == ("lane2", "agent")
    assert roster["agents"]["orchestrator"]["role"] == "orchestrator"
    assert lane2["model"] and lane2["command"] and lane2["cli"]
    assert "--plugin-dir" not in roster["agents"]["lane1"]["command"]  # the lineup's own command
    parsed = team.parse_roster(roster)
    assert (parsed.transport, parsed.socket) == ("rex", "")
    assert parsed.find("lane2").target == got["lane2"]["block"]
    assert isinstance(team.terminal(parsed), team.Rex)


def test_a_roster_for_a_remote_session_names_its_rex_host(env):
    lanes = lanes_up.Lanes(["lane1"], server="mini")
    lanes.session, lanes.blocks = "session:s", {"lane1": "block:b"}
    seat = {"tab": "lane1", "role": "agent", "cli": "claude", "model": "m",
            "reasoning": "high", "model_window": "opus", "command": "claude"}
    got = lanes_up.roster(Path("/runs/r"), lanes, Path("/w"), "Lanes", [seat], {"lane1"})
    assert (got["session"], got["rex_server"]) == ("session:s", "mini")
    parsed = team.parse_roster(got)
    assert parsed.socket == "mini" and parsed.find("lane1").target == "block:b"


def test_running_it_again_with_the_windows_open_changes_nothing(env, capsys):
    assert up(env) == 0
    first = first_line(capsys)
    before = seats(env)
    assert up(env) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == first  # the same run folder
    assert "started 0, 5 were running" in out
    assert tabs(env) == ALL  # no window doubled
    assert seats(env) == before  # nothing typed again


def test_a_rerun_reopens_only_the_closed_seat_and_types_only_into_it(env, capsys):
    assert up(env) == 0
    capsys.readouterr()
    st = state(env)
    s = session_of(env)
    gone = next(w for w in s["windows"] if w["label"] == "lane2")
    s["windows"].remove(gone)  # lane2's window was closed
    lane1 = next(w for w in s["windows"] if w["label"] == "lane1")
    st["blocks"][lane1["blocks"][0]]["typed"] = "already running"
    st["sessions"] = [s]
    save(env, "", st)
    assert up(env) == 0
    assert "started 1, 4 were running" in capsys.readouterr().out
    got = seats(env)
    assert sorted(got) == sorted(ALL)  # lane2 is back
    assert got["lane2"]["typed"].startswith("export TEAM_TRANSPORT=rex TEAM_SEAT=lane2 ")
    assert got["lane1"]["typed"] == "already running"
    assert got["lane2"]["block"] != gone["blocks"][0]  # a new block: Rex never reuses an id


def test_fresh_kills_the_lanes_session_and_starts_the_lineup_in_a_new_run(env, capsys):
    other = {"id": "session:other", "label": "someone-else", "windows": []}
    st = state(env)
    st["sessions"].append(other)
    save(env, "", st)
    assert up(env) == 0
    first = first_line(capsys)
    old = session_of(env)["id"]
    assert up(env, "--fresh") == 0
    second = first_line(capsys)
    assert second != first and Path(first).exists()  # the old run folder is kept
    got = seats(env)
    assert len(got) == len(ALL) and f"TEAM_RUN={second}" in got["lane1"]["typed"]
    assert state(env)["killed"] == [old]  # never someone else's session
    assert session_of(env)["id"] != old and session_of(env, "someone-else")
    assert tabs(env) == ALL


def test_fresh_refuses_to_kill_the_session_it_runs_in(env, capsys, monkeypatch):
    assert up(env) == 0
    capsys.readouterr()
    monkeypatch.setenv("REX_BLOCK", seats(env)["lane2"]["block"])  # this shell is lane2
    assert up(env, "--fresh") == 2
    assert "run it from another terminal" in capsys.readouterr().err
    assert "killed" not in state(env) and tabs(env) == ALL


def test_a_dry_run_opens_nothing(env, capsys):
    assert up(env, "--dry-run") == 0
    out = capsys.readouterr().out
    assert f"rex new lanes -c {env['work']} --window orchestrator" in out
    assert f"rex window new lane1 -s lanes -c {env['work']}" in out
    assert "then types: export TEAM_TRANSPORT=rex TEAM_SEAT=lane1" in out
    assert state(env)["sessions"] == [] and not env["runs"].exists()
    assert {c[0] for c in calls(env)} <= {"ls", "session"}  # it only read


def test_a_dry_run_marks_the_seats_that_run(env, capsys):
    assert up(env) == 0
    capsys.readouterr()
    assert up(env, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "  lane1: running" in out and "then types" not in out


def test_without_rex_it_says_so_and_starts_nothing(env, capsys, monkeypatch):
    monkeypatch.setenv("TEAM_REX", str(env["tmp"] / "no-such-rex"))
    assert up(env) == 2
    assert "rex not found" in capsys.readouterr().err


def test_the_roster_title_can_be_set_and_the_session_keeps_its_label(env, capsys):
    assert up(env, "--workspace", "Mine") == 0
    run = Path(first_line(capsys))
    assert tabs(env) == ALL
    assert json.loads((run / "agents.json").read_text())["lanes_workspace"] == "Mine"
    assert up(env, "--workspace", "Mine") == 0  # found again by that title
    assert capsys.readouterr().out.splitlines()[0] == str(run)


def test_roster_writes_the_team_for_seats_started_by_hand_and_touches_none(env, capsys):
    hand_started(env, ALL[:-2])  # watch and board not started
    assert up(env, "--roster") == 0
    out = capsys.readouterr().out.splitlines()
    run = Path(out[0])
    assert out[1] == "roster: " + " ".join(ALL[:-2])
    assert out[2] == "not running, so not in the roster: watch board"
    roster = json.loads((run / "agents.json").read_text())
    assert list(roster["agents"]) == SEATS[:-1]
    assert (roster["transport"], roster["session"]) == ("rex", "session:h-lanes")
    assert roster["agents"]["lane2"]["block"] == seats(env)["lane2"]["block"]
    assert (run / "brief.md").exists() and (run / "board.md").exists()
    assert all(not s["typed"] for s in seats(env).values())  # nothing typed
    assert {c[0] for c in calls(env)} <= {"ls", "session"}  # nothing started, closed or killed


def test_roster_says_so_when_no_seat_is_running(env, capsys):
    assert up(env, "--roster") == 2
    assert "no seat of this lineup is running here" in capsys.readouterr().err


def test_roster_cannot_be_fresh(env, capsys):
    hand_started(env, ALL)
    assert up(env, "--roster", "--fresh") == 2
    assert "can't be --fresh" in capsys.readouterr().err
    assert len(seats(env)) == len(ALL) and "killed" not in state(env)  # nothing closed


def tailnet(env, monkeypatch, port: str = "9") -> None:
    fake = env["tmp"] / "bin" / "tailscale-fake"
    me = {"Self": {"TailscaleIPs": ["127.0.0.1", "fd7a::1"], "DNSName": ""}}
    fake.write_text(f"#!/bin/sh\necho '{json.dumps(me)}'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("LANES_TAILSCALE", str(fake))
    monkeypatch.setenv("LANES_BOARD_PORT", port)  # nothing listens there


def test_roster_gives_the_board_line_when_the_board_page_is_not_served(
    env, capsys, monkeypatch
):
    tailnet(env, monkeypatch)
    hand_started(env, ALL)
    assert up(env, "--roster") == 0
    out = capsys.readouterr().out
    assert "the board page isn't served yet" in out
    assert "-m http.server 9 --bind 127.0.0.1 --directory" in out


def test_the_board_window_serves_the_board_page_on_the_tailnet(env, capsys, monkeypatch):
    tailnet(env, monkeypatch, "8899")
    assert up(env) == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    typed = seats(env)["board"]["typed"]
    assert f"-m http.server 8899 --bind 127.0.0.1 --directory {run}" in typed
    assert "board.py" in typed  # and it still shows the board
    assert (
        "board page from any Mac on the tailnet: http://127.0.0.1:8899/board.html"
        in out
    )
    assert "opened it" not in out and "opened" not in state(env)  # nothing answers there yet


def test_the_board_page_is_opened_once_in_the_browser_when_it_answers(
    env, capsys, monkeypatch
):
    import functools
    import http.server
    import threading

    (env["tmp"] / "board.html").write_text("<h1>board</h1>")
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(env["tmp"])
    )
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = str(srv.server_address[1])
    tailnet(env, monkeypatch, port)
    try:
        assert up(env) == 0
        assert up(env) == 0  # the board window runs already: not opened again
    finally:
        srv.shutdown()
    assert state(env)["opened"] == [f"http://127.0.0.1:{port}/board.html"]
    assert "opened it in this Mac's browser" in capsys.readouterr().out


def test_without_tailscale_the_board_only_shows(env, capsys):
    assert up(env) == 0
    capsys.readouterr()
    typed = seats(env)["board"]["typed"]
    assert "http.server" not in typed and "board.py" in typed
    assert "opened" not in state(env)


def test_roster_replaces_an_old_roster_that_names_other_blocks_and_models(env, capsys):
    hand_started(env, ALL)
    old = env["runs"] / "11-18-26-studio-e"
    old.mkdir(parents=True)
    stale = {
        "run": old.name,
        "transport": "rex",
        "session": "session:gone",
        "lanes_workspace": "Issue Lanes",
        "agents": {
            t: {"tab_title": t, "block": f"block:gone-{t}", "model": "deepseek-v4-pro"}
            for t in SEATS
        },
    }
    (old / "agents.json").write_text(json.dumps(stale))
    assert up(env, "--roster", "--run", old.name) == 0
    out = capsys.readouterr().out
    assert "roster changed: the old one is kept as" in out
    roster = json.loads((old / "agents.json").read_text())
    assert roster["session"] == "session:h-lanes"
    assert {a["block"] for a in roster["agents"].values()} == {
        seats(env)[t]["block"] for t in SEATS
    }
    assert roster["agents"]["lane2"]["model"] == "gpt-6.2-sol"
    assert all(not s["typed"] for s in seats(env).values())  # still touches no seat


def test_roster_keeps_the_model_a_running_seat_was_started_with(env, capsys):
    assert up(env) == 0
    run = Path(first_line(capsys))
    path = run / "agents.json"
    recorded = json.loads(path.read_text())
    was = {
        "model": "gpt-6.2-sol",
        "command": "codex --model gpt-6.2-sol",
        "cli": "codex",
    }
    recorded["agents"]["lane1"] |= was  # lane1 was started before the lineup changed
    path.write_text(json.dumps(recorded))
    assert up(env, "--roster") == 0
    out = capsys.readouterr().out
    assert (
        "kept the model each was started with: lane1 (gpt-6.2-sol, the lineup has"
        in out
    )
    after = json.loads(path.read_text())["agents"]
    assert {k: after["lane1"][k] for k in was} == was
    assert (
        after["lane2"] == recorded["agents"]["lane2"]
    )  # an unchanged seat is as it was
    # lane1's window is closed and opened again: a new block, so it takes the lineup's model
    st = state(env)
    s = session_of(env)
    s["windows"] = [w for w in s["windows"] if w["label"] != "lane1"]
    st["n"] += 1
    st["blocks"][f"block:new{st['n']}"] = {"cwd": "~", "typed": "", "entered": True}
    s["windows"].append({"id": "window:new", "label": "lane1", "blocks": [f"block:new{st['n']}"]})
    st["sessions"] = [s]
    save(env, "", st)
    assert up(env, "--roster") == 0
    assert "kept the model" not in capsys.readouterr().out
    got = json.loads(path.read_text())["agents"]["lane1"]
    assert got["model"] != "gpt-6.2-sol" and got["block"] == f"block:new{st['n']}"


def test_a_window_that_runs_nothing_is_closed_and_its_seat_starts_again(env, capsys):
    hand_started(env, ["orchestrator", "lane1"], empty=["lane2", "board"])
    assert up(env) == 0
    cap = capsys.readouterr()
    assert "closed windows that run nothing: board, lane2" in cap.err
    assert "started 3, 2 were running" in cap.out
    assert len(state(env)["closed"]) == 2
    got = seats(env)
    assert sorted(got) == sorted(ALL) and tabs(env).count("lane2") == 1
    assert got["orchestrator"]["typed"] == "" and got["lane2"]["typed"]  # only new seats typed


def test_closing_the_last_empty_window_ends_the_session_and_it_is_made_again(env, capsys):
    hand_started(env, [], empty=["orchestrator"])
    assert up(env) == 0
    assert "started 5, 0 were running" in capsys.readouterr().out
    assert tabs(env) == ALL and len(state(env)["sessions"]) == 1


def test_a_dry_run_says_it_would_close_empty_windows_and_closes_none(env, capsys):
    hand_started(env, ["orchestrator"], empty=["lane1"])
    assert up(env, "--dry-run") == 0
    assert "first closes windows that run nothing: lane1" in capsys.readouterr().out
    assert "closed" not in state(env)


def test_nothing_is_closed_when_no_window_is_empty(env):
    assert up(env) == 0
    assert "closed" not in state(env)


def test_a_window_with_a_terminal_that_is_not_a_seat_is_left_alone(env, capsys):
    hand_started(env, ["orchestrator", "scratch"])  # a window of the user's own
    assert up(env) == 0
    assert "scratch" in tabs(env) and "closed" not in state(env)
    assert "started 4, 1 were running" in capsys.readouterr().out


TRIAGE = AGENT_TEAM / "lineups" / "alert-triage.json"
TRIAGE_SEATS = [
    "orchestrator",
    "opus",
    "sonnet",
    "haiku",
    "astra",
    "terra",
    "luna",
    "deepseek",
    "grok",
]


def triage_env(env):
    for cli in ("cursor-agent",):
        exe = env["tmp"] / "bin" / cli
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)


def test_alert_triage_runs_beside_another_team_on_the_same_mac(env, capsys):
    triage_env(env)
    assert up(env) == 0  # the lanes: session lanes, windows orchestrator, lane1, ..., board
    capsys.readouterr()
    lanes_before = seats(env)
    assert up(env, "--lineup", str(TRIAGE)) == 0
    out = capsys.readouterr().out
    assert "session 'triage-lanes' (Alert Triage): started 10, 0 were running" in out
    run = Path(out.splitlines()[0])
    assert tabs(env, "triage-lanes") == [
        *TRIAGE_SEATS,
        "board",
    ]  # windows keep the plain names
    got = seats(env, "triage-lanes")
    for seat in TRIAGE_SEATS:
        assert got[seat]["typed"].startswith(
            f"export TEAM_TRANSPORT=rex TEAM_SEAT={seat} TEAM_RUN={run}; "
        )
    assert "http.server" not in got["board"]["typed"]  # no tailnet in tests
    assert seats(env) == lanes_before  # the lanes' own seats are untouched
    roster = json.loads((run / "agents.json").read_text())
    assert roster["session"] == session_of(env, "triage-lanes")["id"]
    assert roster["agents"]["grok"]["block"] == got["grok"]["block"]
    assert (
        (run / "brief.md")
        .read_text()
        .startswith(f"# Alert Triage brief, run {run.name}")
    )
    assert roster["agents"]["terra"]["reasoning"] == "high"
    assert tabs(env) == ALL
    assert up(env, "--lineup", str(TRIAGE)) == 0  # again: nothing new
    assert "started 0, 10 were running" in capsys.readouterr().out


def test_alert_triage_serves_its_board_on_its_own_port(env, capsys, monkeypatch):
    triage_env(env)
    tailnet(env, monkeypatch)
    monkeypatch.delenv("LANES_BOARD_PORT")
    assert up(env, "--lineup", str(TRIAGE)) == 0
    assert "http.server 8898 " in seats(env, "triage-lanes")["board"]["typed"]
    monkeypatch.setitem(lanes_up.PORT, "lineup", 0)


def test_a_bad_sessions_prefix_is_refused(env, capsys):
    triage_env(env)
    bad = env["tmp"] / "bad.json"
    bad.write_text(
        json.dumps({**json.loads(TRIAGE.read_text()), "sessions": "has space"})
    )
    assert up(env, "--lineup", str(bad)) == 2
    assert "`sessions` must be a name" in capsys.readouterr().err


def test_agent_team_is_found_in_a_plugin_install(tmp_path):
    # Claude Code installs each plugin at <cache>/<marketplace>/<plugin>/<version>; the newest
    # rex-agent-team beside rex-issue-lanes is the one the lanes run on.
    mkt = tmp_path / "cache" / "rex-agent-teams"
    here = mkt / "rex-issue-lanes" / "0.3.0" / "scripts"
    here.mkdir(parents=True)
    shutil.copy(lanes_up.__file__, here / "lanes_up.py")
    real = AGENT_TEAM / "scripts"
    for version, age in (("0.7.0", 1000), ("0.8.0", 0)):
        d = mkt / "rex-agent-team" / version
        d.mkdir(parents=True)
        (d / "scripts").symlink_to(real, target_is_directory=True)
        os.utime(d, (time.time() - age, time.time() - age))
    env = {k: v for k, v in os.environ.items() if k != "AGENT_TEAM_DIR"}
    got = subprocess.run(
        [sys.executable, str(here / "lanes_up.py"), "--agent-team"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert got.returncode == 0 and got.stdout == f"{mkt / 'rex-agent-team' / '0.8.0'}\n"
    env["AGENT_TEAM_DIR"] = str(AGENT_TEAM)
    got = subprocess.run(
        [sys.executable, str(here / "lanes_up.py"), "--agent-team"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert got.stdout == f"{AGENT_TEAM.resolve()}\n"


@pytest.fixture
def mac1(env, monkeypatch):
    """This Mac views mac1, whose seats are the fake Rex server's sessions for host mac1; the
    board page is not served (nothing listens on port 9)."""
    monkeypatch.setenv("LANES_SSH", str(env["tmp"] / "bin" / "ssh"))
    monkeypatch.setenv("FAKE_SSH_HOSTNAME", "127.0.0.1")
    monkeypatch.setenv("LANES_BOARD_PORT", "9")
    return env


def view(*extra: str) -> int:
    return lanes_up.main(["--view-from", "mac1", *extra])


def test_view_from_reads_the_hosts_rex_server_and_touches_nothing(mac1, capsys):
    hand_started(mac1, FULL_ALL, host="mac1")
    assert view() == 0
    out = capsys.readouterr().out
    assert "session 'lanes' on mac1 (session:h-lanes)" in out
    rows = {ln.split()[0]: ln.split()[1] for ln in out.splitlines() if ln.split()[1:] == ["live"]}
    assert list(rows) == FULL_ALL and "MISSING" not in out
    assert "add mac1 with `rex hosts`" in out
    assert {c[0] for c in calls(mac1, "mac1")} <= {"ls", "session"}  # read only
    assert state(mac1)["sessions"] == [] and calls(mac1) == []  # this Mac's server never asked


def test_view_from_reads_a_prefixed_lineups_session(mac1, capsys):
    hand_started(mac1, [*TRIAGE_SEATS, "board"], label="triage-lanes", host="mac1")
    assert view("--lineup", str(TRIAGE)) == 0
    assert "session 'triage-lanes' on mac1" in capsys.readouterr().out


def test_view_from_names_the_seats_that_are_not_running(mac1, capsys):
    hand_started(mac1, [t for t in FULL_ALL if t != "lane10"], host="mac1")
    assert view() == 1
    cap = capsys.readouterr()
    assert any(ln.split() == ["lane10", "MISSING"] for ln in cap.out.splitlines())
    assert "not running on mac1: lane10" in cap.err


def test_view_from_says_so_when_nothing_runs_there(mac1, capsys):
    assert view() == 2
    assert "no seat of this lineup is running on mac1" in capsys.readouterr().err


def test_view_from_opens_the_board_page_when_the_host_serves_it(mac1, monkeypatch, capsys):
    import functools
    import http.server
    import threading

    (mac1["tmp"] / "board.html").write_text("<h1>board</h1>")
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(mac1["tmp"])
    )
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    monkeypatch.setenv("LANES_BOARD_PORT", str(port))
    hand_started(mac1, FULL_ALL, host="mac1")
    try:
        assert view() == 0
        page = f"http://127.0.0.1:{port}/board.html"
        assert state(mac1)["opened"] == [page]  # opened on this Mac, not on mac1
        assert "opened" not in state(mac1, "mac1")
        assert view("--dry-run") == 0
        assert state(mac1)["opened"] == [page]  # a dry run opens nothing more
    finally:
        srv.shutdown()
    assert f"board page: {page}" in capsys.readouterr().out


def test_view_from_cannot_be_fresh_or_roster(mac1, capsys):
    hand_started(mac1, FULL_ALL, host="mac1")
    for flag in ("--fresh", "--roster"):
        assert view(flag) == 2
        assert "--view-from only looks" in capsys.readouterr().err
    assert len(seats(mac1, host="mac1")) == len(FULL_ALL) and "killed" not in state(mac1, "mac1")
