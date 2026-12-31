"""server/rex-start-agents: the server's seats and their commands come from the plugin's lineup
(lineups/server.json on lineups/server-roster.json), the team is one Rex session with a window per
seat, and the registry the server's orchestrator messages from is written from it. `rex` is a fake
($TEAM_REX = fakerex) that keeps sessions, windows and typed lines in a JSON file and records its
calls; it runs inside the test process, so a whole team starts in milliseconds."""

from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
START = PLUGIN / "server" / "rex-start-agents"
ROSTER = json.loads((PLUGIN / "lineups" / "server-roster.json").read_text())
sys.path.insert(0, str(PLUGIN / "scripts"))
import orchestra  # noqa: E402

# the roster writes {model} and {reasoning}; what starts is each seat with them filled in
FILLED = [orchestra.fill(s) for s in ROSTER["seats"]]
SEATS = ["orchestrator", *(f"agent{i}" for i in range(1, len(ROSTER["seats"]) + 1))]
HOST_REPO = "/srv/repo"
PLUGIN_ON_HOST = f"{HOST_REPO}/plugins/rex-agent-team"

FAKE_REX = r"""#!{python}
import json, os, sys
path = os.environ["FAKE_REX_STATE"]
st = json.load(open(path))
argv = sys.argv[1:]
st["calls"].append(argv)
cmd = argv[0]
VALUED = {"-c", "--window", "-s", "-b", "-S"}
pos, flags, i = [], {}, 1
while i < len(argv):
    a = argv[i]
    if a == "--":
        flags["--"] = argv[i + 1:]
        break
    if a in VALUED:
        flags[a] = argv[i + 1]
        i += 2
        continue
    if not a.startswith("-"):
        pos.append(a)
    i += 1

def nid(kind):
    st["n"] += 1
    return "%s:%d" % (kind, st["n"])

def window(label):
    w = {"window_id": nid("window"), "label": label, "block_id": nid("block")}
    return w

def out(obj):
    print(json.dumps(obj))

def find(sid):
    for label, s in st["sessions"].items():
        if s["session_id"] == sid:
            return label, s
    sys.exit(1)

if cmd == "ls":
    out({"sessions": [{"session_id": s["session_id"], "label": l} for l, s in st["sessions"].items()]})
elif cmd == "new":
    w = window(flags["--window"])
    sid = nid("session")
    st["sessions"][pos[0]] = {"session_id": sid, "windows": [w]}
    out({"session_id": sid, "initial_windows": [{"window_id": w["window_id"], "block_ids": [w["block_id"]]}]})
elif cmd == "session" and argv[1] == "inspect":
    sid = argv[2]
    label, s = find(sid)
    out({"session_id": sid, "label": label, "windows": [
        {"window_id": w["window_id"], "label": w["label"], "layers": [{"blocks": [
            {"block_id": w["block_id"], "creator_name": "com.superlogical.terminal"}]}]}
        for w in s["windows"]]})
elif cmd == "window" and argv[1] == "new":
    label, s = find(flags["-s"])
    w = window(pos[1])
    s["windows"].append(w)
    out({"window_id": w["window_id"], "block_ids": [w["block_id"]]})
elif cmd == "window" and argv[1] == "rename":
    label, s = find(flags["-s"])
    for w in s["windows"]:
        if w["window_id"] == pos[1]:
            w["label"] = pos[2]
elif cmd == "window" and argv[1] == "close":
    label, s = find(flags["-s"])
    s["windows"] = [w for w in s["windows"] if w["window_id"] != pos[1]]
    if not s["windows"]:
        del st["sessions"][label]
elif cmd == "send" and "-b" in flags:
    st["typed"].append([flags["-b"], flags["--"][0]])
elif cmd == "block" and argv[1] == "call":
    if flags["-b"] in st["exited"]:
        fg = {"pid": 10, "name": "zsh", "argv0": "-zsh"}
        anc = [{"pid": 1, "name": "login"}]
    else:
        fg = {"pid": 50, "name": "claude", "argv0": "claude"}
        anc = [{"pid": 10, "name": "zsh"}, {"pid": 1, "name": "login"}]
    out({"last_exit": None, "child": {"pid": 1, "name": "login"}, "foreground": fg, "ancestors": anc})
json.dump(st, open(path, "w"))
"""


FAKE_CODE = compile(FAKE_REX, "fakerex", "exec")
REAL_RUN = subprocess.run


def fake_run(argv, **kw):
    """subprocess.run, except that `fakerex ARGS` runs the fake rex in this process."""
    if argv[0] != "fakerex":
        return REAL_RUN(argv, **kw)
    out, code, saved = io.StringIO(), 0, sys.argv
    sys.argv = ["fakerex", *argv[1:]]
    try:
        with contextlib.redirect_stdout(out):
            exec(FAKE_CODE, {"__name__": "fakerex"})
    except SystemExit as stop:
        code = stop.code or 0
    finally:
        sys.argv = saved
    return subprocess.CompletedProcess(argv, code, out.getvalue(), "")


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"calls": [], "sessions": {}, "typed": [], "exited": [], "n": 0}))
    work = tmp_path / "repo"
    work.mkdir()
    monkeypatch.setenv("FAKE_REX_STATE", str(state))
    monkeypatch.setenv("TEAM_REX", "fakerex")
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setenv("TEAM_PAUSE", "0")
    monkeypatch.setenv("ORCHESTRA_WATCH", "0")  # the fake run must not start real watchers
    monkeypatch.setenv("ORCHESTRA_REGISTRY", str(tmp_path / "registry" / "agents.json"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    # The server's lineup without its Postgres store: these tests are about the seats, and must never
    # reach the team's real database or state folder
    monkeypatch.setenv("AGENT_TEAM_STATE", str(tmp_path / "agent-team"))
    monkeypatch.setenv("PATH", os.environ["PATH"])  # the script prepends ~/.local/bin; restored after
    lineups = tmp_path / "lineups"
    lineups.mkdir()
    lineup = json.loads((PLUGIN / "lineups" / "server.json").read_text())
    lineup.pop("store", None)
    lineup["host_repo"] = HOST_REPO
    (lineups / "server.json").write_text(json.dumps(lineup))
    (lineups / "server-roster.json").write_text((PLUGIN / "lineups" / "server-roster.json").read_text())
    return {"state": state, "work": work, "registry": tmp_path / "registry" / "agents.json",
            "lineup": lineups / "server.json", "module": load()}


def start(env, *args: str) -> SimpleNamespace:
    """rex-start-agents on the env's lineup, run in this process: its exit code and output."""
    out, err, code = io.StringIO(), io.StringIO(), 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            env["module"].main(["--lineup", str(env["lineup"]), *args])
        except SystemExit as stop:
            if isinstance(stop.code, str):
                print(stop.code, file=sys.stderr)
                code = 1
            else:
                code = stop.code or 0
    return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())


def state(env) -> dict:
    return json.loads(env["state"].read_text())


def seed(env, seats, label="server", directory=None, launches=None, exited=(), run="", extra=None):
    """A session LABEL already running SEATS, each a window with a record in the registry."""
    st = state(env)
    windows, records = [], {}
    for name in seats:
        st["n"] += 1
        w = {"window_id": f"window:s{st['n']}", "label": name, "block_id": f"block:s{st['n']}"}
        windows.append(w)
        records[w["block_id"]] = {"seat": name, "window": w["window_id"], "run": run,
                                  "directory": str(directory or env["work"])}
        if launches and name in launches:
            records[w["block_id"]]["launch"] = launches[name]
        if name in exited:
            st["exited"].append(w["block_id"])
    st["n"] += 1
    st["sessions"][label] = {"session_id": f"session:s{st['n']}", "windows": windows}
    env["state"].write_text(json.dumps(st))
    registry = {"launches": records, **(extra or {})}
    env["registry"].parent.mkdir(exist_ok=True)
    env["registry"].write_text(json.dumps(registry))
    return records


def labels(env, session="server") -> list[str]:
    return [w["label"] for w in state(env)["sessions"][session]["windows"]]


def test_the_seat_names_come_from_the_servers_roster(env):
    r = start(env, "--names")
    assert r.returncode == 0 and r.stdout.split() == SEATS
    assert state(env)["calls"] == []  # asking for the names touches no session


def test_a_dry_run_starts_nothing(env):
    r = start(env, "--dry-run", str(env["work"]))
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert len(lines) == len(SEATS)
    assert lines[0].startswith("orchestrator: would start (new session) in ")
    assert lines[1] == (
        f"agent1: would start (new window in its session) in {env['work']}: {FILLED[0]['command']}"
    )
    assert {c[0] for c in state(env)["calls"]} == {"ls"}
    assert not env["registry"].exists()


def test_every_seat_starts_in_one_session_with_the_roster_command_and_the_registry_matches(env):
    env["registry"].parent.mkdir()
    env["registry"].write_text(
        json.dumps(
            {
                "run": "11-20-26",
                "agents": {"agent1": {"model": "old", "surface_id": "S1"}, "gone": {}},
            }
        )
    )
    r = start(env, "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    st = state(env)
    assert list(st["sessions"]) == ["server"]  # one session, a window per seat
    assert labels(env) == SEATS
    new = next(c for c in st["calls"] if c[0] == "new")
    assert new[1] == "server" and new[new.index("-c") + 1] == str(env["work"])
    typed = dict(st["typed"])
    registry = json.loads(env["registry"].read_text())
    block = {n: a["block"] for n, a in registry["agents"].items()}
    # no run here (no store): the transport is exported, the seat and run are not
    last = typed[block[SEATS[-1]]]
    assert last == "export TEAM_TRANSPORT=rex; pi --approve " + FILLED[-1]["command"].removeprefix("pi ")
    lead = typed[block["orchestrator"]]
    assert lead.startswith(
        "export TEAM_TRANSPORT=rex; "
        '[ -n "$BASH_VERSION$ZSH_VERSION" ] && eval \'unalias claude 2>/dev/null; function claude { case "$*" in '
        f'*--plugin-dir*) command claude "$@";; *) command claude --plugin-dir {PLUGIN_ON_HOST} "$@";; esac; }}\'; '
        f"claude --plugin-dir {PLUGIN_ON_HOST} --dangerously")
    assert typed[block["agent4"]].startswith("export TEAM_TRANSPORT=rex; codex ")  # not claude: no plugin dir
    assert registry["run"] == "11-20-26"  # what an earlier writer put there is kept
    assert (registry["transport"], registry["session"]) == ("rex", st["sessions"]["server"]["session_id"])
    assert registry["workspace"] == "server" and "rex_server" not in registry
    assert list(registry["agents"]) == ["agent1", *SEATS[:1], *SEATS[2:]]
    one = registry["agents"]["agent1"]
    assert (one["model"], one["command"], one["surface_id"]) == (
        FILLED[0]["model"], FILLED[0]["command"], "S1")
    assert one["block"].startswith("block:") and one["tab_title"] == "agent1"
    lead = registry["agents"]["orchestrator"]
    assert (lead["role"], lead["model"]) == ("orchestrator", ROSTER["orchestrator"]["model"])
    # the records tmux kept in window options: seat, directory and what it was launched with
    rec = registry["launches"][one["block"]]
    assert (rec["seat"], rec["directory"], rec["launch"]["model"]) == (
        "agent1", str(env["work"]), FILLED[0]["model"])


def test_a_seat_left_running_keeps_the_model_it_was_launched_with(env):
    # agent2's selected window was launched with model X; the registry says another window's Y
    x = {"cli": "claude", "model": "X", "reasoning": "high", "model_window": "x", "command": "claude --model X"}
    seed(env, SEATS, launches={"agent2": x}, extra={"agents": {
        "orchestrator": {"model": "claude-fable-5", "command": "old"},
        "agent2": {"model": "Y", "command": "claude --model Y"},
    }})
    r = start(env, "--missing-only", "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    registry = json.loads(env["registry"].read_text())["agents"]
    lead = registry["orchestrator"]
    assert (lead["model"], lead["command"]) == ("claude-fable-5", "old")  # what really runs
    assert lead["block"].startswith("block:") and lead["role"] == "orchestrator"
    assert (registry["agent2"]["model"], registry["agent2"]["command"]) == ("X", "claude --model X")
    # a running seat with no record takes the lineup's, the best there is to go on
    assert registry["agent1"]["model"] == ROSTER["seats"][0]["model"]
    assert state(env)["typed"] == []


def test_missing_only_leaves_a_running_seat_alone(env):
    seed(env, SEATS[:-1])
    r = start(env, "--missing-only", str(env["work"]))
    assert r.returncode == 0, r.stderr
    started = [c for c in state(env)["calls"] if c[:2] == ["window", "new"]]
    assert [c[2] for c in started] == [SEATS[-1]]
    assert labels(env) == SEATS


def test_a_seat_whose_program_exited_is_closed_and_started_again(env):
    seed(env, SEATS, exited=["agent3"])
    r = start(env, "--missing-only", str(env["work"]))
    assert r.returncode == 0, r.stderr
    calls = state(env)["calls"]
    assert [c[2] for c in calls if c[:2] == ["window", "new"]] == ["agent3"]
    assert [c[:2] for c in calls if c[:2] == ["window", "close"]] == [["window", "close"]]
    assert labels(env).count("agent3") == 1  # the exited window is gone, a new one runs
    registry = json.loads(env["registry"].read_text())
    assert sorted(r["seat"] for r in registry["launches"].values()) == sorted(SEATS)


def test_missing_only_routes_to_the_live_window_when_the_named_one_exited(env):
    other = env["work"].parent / "old-repo"
    other.mkdir()
    records = seed(env, SEATS, directory=other)
    # agent1 was started again in `work`: that window took the name, the older one was set aside
    st = state(env)
    old = next(w for w in st["sessions"]["server"]["windows"] if w["label"] == "agent1")
    old["label"] = "agent1@old-repo"
    st["sessions"]["server"]["windows"].append(
        {"window_id": "window:w9", "label": "agent1", "block_id": "block:w9"})
    st["exited"].append("block:w9")  # and its program has exited since
    env["state"].write_text(json.dumps(st))
    records["block:w9"] = {"seat": "agent1", "window": "window:w9", "run": "", "directory": str(env["work"])}
    env["registry"].write_text(json.dumps({"launches": records}))
    r = start(env, "--missing-only", "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    assert [w["window_id"] for w in state(env)["sessions"]["server"]["windows"]
            if w["label"] == "agent1"] == [old["window_id"]]  # the dead one is gone, the live one is named
    assert not [c for c in state(env)["calls"] if c[:2] == ["window", "new"]]
    registry = json.loads(env["registry"].read_text())
    assert registry["agents"]["agent1"]["block"] == old["block_id"]  # routing points at the live agent
    assert "block:w9" not in registry["launches"]


def test_a_launcher_that_waited_for_the_lock_reads_what_the_one_before_it_wrote(env, monkeypatch):
    records = seed(env, SEATS)
    written = env["registry"].read_text()
    env["registry"].unlink()  # the first launcher has not written its records yet
    real = env["module"].fcntl.flock

    def flock(lock, how):
        real(lock, how)
        env["registry"].write_text(written)  # it has, by the time the lock is ours

    monkeypatch.setattr(env["module"].fcntl, "flock", flock)
    r = start(env, "--missing-only", str(env["work"]))
    assert r.returncode == 0, r.stderr
    assert "started outside the plugin" not in r.stderr
    assert json.loads(env["registry"].read_text())["launches"].keys() == records.keys()


def test_non_claude_seats_start_with_the_teams_hooks_and_their_files_stay_out_of_git(env):
    subprocess.run(["git", "init", "-q", str(env["work"])], check=True)
    r = start(env, str(env["work"]))
    assert r.returncode == 0, r.stderr
    assert (env["work"] / ".grok/hooks/agent-team.json").is_file()  # Grok reads its own file
    assert not (env["work"] / ".agents").exists()
    # in a run, Codex, Antigravity and Pi take them on the command line, from this machine's checkout
    m, hooks = load(), orchestra.HOOKS
    lines = {s["cli"]: m.launch_line({**s, "tab": "agent1"}, Path("/r/run"), "/p", ["/w"]) for s in FILLED}
    assert f"; {hooks}/codex codex " in lines["codex"]
    assert lines["agy"].endswith(f" --add-dir {hooks}/antigravity")
    assert f"; pi -e {hooks}/pi.ts " in lines["pi"]
    assert str(hooks) not in lines["cursor-agent"] and str(hooks) not in lines["claude"]
    status = subprocess.run(["git", "-C", str(env["work"]), "status", "--porcelain"],
                            capture_output=True, text=True, check=True)
    assert status.stdout == ""


def test_a_running_seat_with_no_window_in_the_directory_gets_one_there(env):
    other = env["work"].parent / "old-repo"
    other.mkdir()
    seed(env, SEATS, directory=other)
    r = start(env, str(env["work"]))
    assert r.returncode == 0, r.stderr
    got = labels(env)
    assert got.count("agent1") == 1 and "agent1@old-repo" in got  # the older window made room
    registry = json.loads(env["registry"].read_text())
    now = [rec for rec in registry["launches"].values()
           if rec["seat"] == "agent1" and rec["directory"] == str(env["work"])]
    assert len(now) == 1 and len(registry["launches"]) == 2 * len(SEATS)  # no --missing-only: every seat got one there


def test_a_seat_with_a_window_in_the_directory_selects_it(env):
    other = env["work"].parent / "old-repo"
    other.mkdir()
    records = seed(env, ["orchestrator", "agent1"], directory=other)
    # agent1 also has a window in `work`, set aside under another label
    st = state(env)
    st["n"] += 1
    w = {"window_id": "window:w9", "label": "agent1@repo", "block_id": "block:w9"}
    st["sessions"]["server"]["windows"].append(w)
    env["state"].write_text(json.dumps(st))
    records["block:w9"] = {"seat": "agent1", "window": "window:w9", "run": "", "directory": str(env["work"])}
    env["registry"].write_text(json.dumps({"launches": records}))
    r = start(env, "--dry-run", str(env["work"]))
    assert "agent1: running in" in r.stdout and "would select window window:w9" in r.stdout
    r = start(env, str(env["work"]))
    assert r.returncode == 0, r.stderr
    by_block = {w["block_id"]: w["label"] for w in state(env)["sessions"]["server"]["windows"]}
    assert by_block["block:w9"] == "agent1"  # selected: it has the seat's name now
    assert by_block["block:s2"] == "agent1@old-repo"
    started = [c[2] for c in state(env)["calls"] if c[:2] == ["window", "new"]]
    assert "agent1" not in started  # selected, not started again


def test_a_window_nobody_recorded_is_left_alone(env):
    seed(env, ["orchestrator"])
    registry = json.loads(env["registry"].read_text())
    registry["launches"] = {}
    env["registry"].write_text(json.dumps(registry))
    r = start(env, "--missing-only", str(env["work"]))
    assert r.returncode == 0, r.stderr
    assert "orchestrator: started outside the plugin; left alone" in r.stderr
    assert labels(env).count("orchestrator") == 1


def second_team(env, **extra) -> None:
    """The env's lineup turned into a second team on the same server."""
    lineup = json.loads(env["lineup"].read_text())
    lineup.update({"lineup": "datasets", "sessions": "ds-", "board_port": 8896}, **extra)
    env["lineup"].write_text(json.dumps(lineup))


def test_a_second_team_runs_its_seats_in_its_own_prefixed_session(env):
    second_team(env)
    assert start(env, "--names").stdout.split() == SEATS  # seats keep their names
    assert (start(env, "--prefix").stdout, start(env, "--workspace").stdout) == ("ds-\n", "ds-datasets\n")
    assert start(env, "--team").stdout == "datasets\n"
    r = start(env, "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    assert list(state(env)["sessions"]) == ["ds-datasets"]
    assert labels(env, "ds-datasets") == SEATS
    registry = json.loads(env["registry"].read_text())["agents"]
    assert list(registry) == SEATS and all(a["block"].startswith("block:") for a in registry.values())


def test_the_first_team_ignores_the_second_teams_session(env):
    seed(env, SEATS, label="ds-datasets")
    env["registry"].unlink()
    r = start(env, "--missing-only", str(env["work"]))
    assert r.returncode == 0, r.stderr
    assert sorted(state(env)["sessions"]) == ["ds-datasets", "server"]
    assert labels(env) == SEATS


def test_without_a_prefix_the_session_is_named_for_the_team(env):
    assert (start(env, "--prefix").stdout, start(env, "--workspace").stdout) == ("\n", "server\n")


@pytest.mark.parametrize("bad", ["ds team", "-ds", 7])
def test_a_bad_prefix_is_refused(env, bad):
    second_team(env, sessions=bad)
    r = start(env, "--prefix")
    assert r.returncode == 1 and "`sessions` must be a name" in r.stderr


# --------------------------------------------------------------------- units: the pure helpers


def load():
    loader = importlib.machinery.SourceFileLoader("rex_start_agents", str(START))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def process(fg_pid, fg_name, ancestors, child=1, argv0=None):
    return {"child": {"pid": child, "name": "login"},
            "foreground": {"pid": fg_pid, "name": fg_name, "argv0": argv0 or fg_name},
            "ancestors": [{"pid": p, "name": n} for p, n in ancestors]}


@pytest.mark.parametrize("info,gone", [
    (process(50, "claude", [(10, "zsh"), (1, "login")]), False),          # the CLI is running
    (process(10, "zsh", [(1, "login")], argv0="-zsh"), True),             # back at the shell prompt
    (process(10, "zsh", [], child=10), True),                             # Linux: the shell is the child
    (process(60, "bash", [(50, "claude"), (10, "zsh"), (1, "login")]), False),  # a tool of the CLI
    ({"child": {"pid": 1}}, True),                                        # nothing in the foreground
])
def test_a_program_has_exited_when_the_shell_is_back_in_the_foreground(info, gone):
    assert load().rexcli.program_exited(info) is gone


def test_only_a_claude_command_gets_the_plugin_dir_after_its_program():
    m = load()
    assert m.with_plugin("claude --model x", "/p") == "claude --plugin-dir /p --model x"
    assert m.with_plugin("/usr/local/bin/claude --model x", "/p") == "/usr/local/bin/claude --plugin-dir /p --model x"
    assert m.with_plugin("claude", "/p") == "claude --plugin-dir /p"
    assert m.with_plugin("codex --model x", "/p") == "codex --model x"
    assert m.with_plugin("claudex --model x", "/p") == "claudex --model x"
    assert m.with_plugin("claude --model x", "/a b") == "claude --plugin-dir '/a b' --model x"


def test_the_launch_line_exports_the_transport_and_the_seat_and_run():
    m = load()
    codex = m.launch_line({"tab": "agent4", "command": "codex"}, None, "/p", ["/w"])
    # no run, no hooks: they act only with TEAM_RUN set
    assert codex.startswith("export TEAM_TRANSPORT=rex; codex --dangerously-bypass-hook-trust ")
    in_run = m.launch_line({"tab": "agent4", "command": "codex"}, Path("/r/run 1"), "/p", ["/w"])
    assert f"; {orchestra.HOOKS}/codex codex --dangerously-bypass-hook-trust " in in_run
    claude = m.launch_line({"tab": "agent1", "command": "claude --x"}, Path("/r/run 1"), "/p", ["/w"])
    assert claude == (
        "export TEAM_TRANSPORT=rex TEAM_SEAT=agent1 TEAM_RUN='/r/run 1'; "
        '[ -n "$BASH_VERSION$ZSH_VERSION" ] && eval \'unalias claude 2>/dev/null; function claude { case "$*" in '
        '*--plugin-dir*) command claude "$@";; *) command claude --plugin-dir /p "$@";; esac; }\'; '
        "claude --plugin-dir /p --x --name 'run 1-agent1'")
    assert "function" not in codex + in_run


@pytest.mark.parametrize("team_run", [None, Path("/r/run 1")], ids=["no-run", "in-run"])
@pytest.mark.parametrize(
    ("command", "has_env"),
    [
        ("grok --yolo --model grok-4.7-high", True),
        ("cursor-agent --yolo --model grok-4.7-high", True),
        ("claude --x", False),
        ("codex", False),
        ("agy --model gemini-helium-high", False),
        ("pi --model deepseek/deepseek-flash", False),
    ],
)
def test_server_launch_line_exports_grok_prompt_suggestions_only_for_grok_seats(team_run, command, has_env):
    m = load()
    line = m.launch_line({"tab": "agent8", "command": command}, team_run, "/p", ["/w"])
    exports = line.split(";", 1)[0]
    assert ("GROK_PROMPT_SUGGESTIONS=0" in exports.split()) is has_env


# ---------------------------------------------- a run: reconnect, new seats, and the board window


@pytest.fixture
def with_store(env, monkeypatch, tmp_path):
    """The lineup keeps a run record: the store and the tailnet are fakes, the Rex session is the fake's."""
    lineup = json.loads(env["lineup"].read_text())
    lineup["store"] = "postgresql:///fake"
    env["lineup"].write_text(json.dumps(lineup))
    module = env["module"]
    run = tmp_path / "runs" / "2026-12-05-0900"
    run.mkdir(parents=True)
    (run / module.store.STORE_FILE).write_text("{}")
    written = []

    class FakeStore:
        def write_roster(self, data):
            written.append(data)

    monkeypatch.setattr(module.store, "store_for", lambda r: FakeStore())
    monkeypatch.setattr(module.teamrun, "tailnet", lambda: ("100.1.2.3", "box.tail.ts.net"))
    monkeypatch.setattr(module.teamrun, "start", lambda *a, **k: pytest.fail("a run was running"))
    return module, run, written


def run_start(module, env, *args):
    r = start(env, *args)
    assert r.returncode == 0, r.stderr
    sys.stderr.write(r.stderr)  # for the tests that read it with capsys


def test_reconnecting_a_fake_server_starts_no_background_watchers(env, with_store, monkeypatch):
    module, run, _ = with_store
    seed(env, SEATS, run=str(run))
    popen = subprocess.Popen

    def check_launch(argv, *args, **kwargs):
        if kwargs.get("start_new_session"):
            pytest.fail(f"detached process in a fake run: {argv}")
        return popen(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", check_launch)
    run_start(module, env, "--missing-only", str(env["work"]))


def test_seats_started_into_a_running_run_join_it_and_the_board_window_serves_it(env, with_store):
    module, run, written = with_store
    seed(env, SEATS[:-1], run=str(run))
    run_start(module, env, "--missing-only", "--refresh-routing", str(env["work"]))
    typed = dict(state(env)["typed"])
    new_seat = next(w for w in state(env)["sessions"]["server"]["windows"] if w["label"] == SEATS[-1])
    assert typed[new_seat["block_id"]].startswith(
        f"export TEAM_TRANSPORT=rex TEAM_SEAT={SEATS[-1]} TEAM_RUN={run}; ")
    board = next(w for w in state(env)["sessions"]["server"]["windows"] if w["label"] == "board")
    assert typed[board["block_id"]] == (
        f"{sys.executable} {PLUGIN}/scripts/board_server.py --run {run} --bind 100.1.2.3 --port 8897")
    registry = json.loads(env["registry"].read_text())
    assert (registry["run"], registry["scratch"]) == (run.name, str(run))
    assert written[0]["transport"] == "rex" and written[0]["run"] == run.name
    assert list(written[0]["agents"]) == SEATS
    assert registry["launches"][board["block_id"]]["seat"] == "board"


def test_the_board_window_of_the_same_run_is_left_running_and_another_runs_is_replaced(env, with_store):
    module, run, written = with_store
    seed(env, SEATS, run=str(run))
    run_start(module, env, "--missing-only", str(env["work"]))
    assert labels(env).count("board") == 1
    run_start(module, env, "--missing-only", str(env["work"]))
    assert labels(env).count("board") == 1 and [c for c in state(env)["calls"] if c[:2] == ["window", "close"]] == []
    # a board for another run is closed and started for this one
    registry = json.loads(env["registry"].read_text())
    for rec in registry["launches"].values():
        if rec["seat"] == "board":
            rec["run"] = "/old/run"
    env["registry"].write_text(json.dumps(registry))
    run_start(module, env, "--missing-only", str(env["work"]))
    assert labels(env).count("board") == 1
    assert len([c for c in state(env)["calls"] if c[:2] == ["window", "close"]]) == 1


def test_a_seat_whose_run_folder_is_gone_is_left_alone(env, with_store, capsys):
    module, run, written = with_store
    seed(env, SEATS[:-1], run=str(run))
    registry = json.loads(env["registry"].read_text())
    for rec in registry["launches"].values():
        if rec["seat"] == "agent2":
            rec["run"] = "/gone"
    env["registry"].write_text(json.dumps(registry))
    run_start(module, env, "--missing-only", "--refresh-routing", str(env["work"]))
    assert "agent2: its run /gone is gone; left alone" in capsys.readouterr().err
    assert "agent2" not in written[0]["agents"] and "agent1" in written[0]["agents"]


def test_seats_running_only_in_windows_set_aside_keep_their_run(env, with_store):
    module, run, written = with_store
    seed(env, SEATS, run=str(run))
    st = state(env)
    for w in st["sessions"]["server"]["windows"]:
        w["label"] += "@old-repo"
    env["state"].write_text(json.dumps(st))
    run_start(module, env, "--missing-only", "--refresh-routing", str(env["work"]))  # no new run starts
    assert [name for name in labels(env) if name != "board"] == SEATS
    assert written[0]["run"] == run.name


def test_a_reconnect_with_no_directory_keeps_the_runs_repo_folder(env, with_store, monkeypatch, tmp_path):
    module, run, written = with_store
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))  # the default directory, as the Mac's reconnect uses
    roster = {"dir": str(env["work"])}

    class Kept:
        def roster_data(self):
            return roster

        def write_roster(self, data):
            written.append(data)

    monkeypatch.setattr(module.store, "store_for", lambda r: Kept())
    seed(env, SEATS, run=str(run))
    run_start(module, env, "--missing-only", "--refresh-routing")
    assert written[-1]["dir"] == str(env["work"])  # the PR queue reads the repo from it
    other = tmp_path / "other"
    other.mkdir()
    run_start(module, env, "--missing-only", "--refresh-routing", str(other))
    assert written[-1]["dir"] == str(other.resolve())  # a directory given is the run's from now on


def test_a_new_run_starts_when_no_seat_is_running(env, with_store, monkeypatch):
    module, run, written = with_store
    started = []

    class Started:
        pass

    def start_run(*a, **k):
        started.append(a)
        s = Started()
        s.run = run
        return s

    popen = subprocess.Popen

    def no_watchers(argv, *args, **kwargs):
        assert not any(Path(str(arg)).name in ("board.py", "minder.py", "pr_queue.py") for arg in argv)
        return popen(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", no_watchers)
    monkeypatch.setattr(module.teamrun, "start", start_run)
    run_start(module, env, "--refresh-routing", str(env["work"]))
    assert len(started) == 1 and [name for name in labels(env) if name != "board"] == SEATS
    first = state(env)["typed"][0][1]
    assert f"TEAM_SEAT=orchestrator TEAM_RUN={run};" in first


def test_the_board_url_needs_a_store(env):
    r = start(env, "--board-url")
    assert r.returncode == 1 and "no store" in r.stderr


def test_every_python_script_runs_on_the_python3_first_on_path():
    # a fixed /usr/bin/python3 is the system's own, older than board.py's floor on a Mac
    pinned = [p.relative_to(PLUGIN) for p in PLUGIN.rglob("*") if p.is_file() and "tests" not in p.parts
              and (head := p.read_bytes()[:40]).startswith(b"#!") and b"python" in head
              and not head.startswith(b"#!/usr/bin/env python3")]
    assert pinned == []
