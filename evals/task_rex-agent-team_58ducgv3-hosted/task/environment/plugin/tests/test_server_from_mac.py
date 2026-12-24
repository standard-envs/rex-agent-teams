"""server/rex-server-orchestra, the Mac side of the Linux server team (launch/server-from-mac).
ssh and the Rex CLI are faked; nothing reaches a server."""

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "server/rex-server-orchestra"
sys.path.insert(0, str(SCRIPT.parents[1] / "scripts"))
import rexcli  # noqa: E402

SESSION = "session:abc"


def load(monkeypatch, lineup=None, fake=True, hosts=("server",), refused=False):
    """The script as a module, with its ssh calls (`run`) answered as the server would and the Rex
    CLI faked: HOSTS are the labels the Mac's Rex knows, REFUSED makes the app refuse a request."""
    if lineup is None:
        monkeypatch.delenv("AGENT_TEAM_SERVER_LINEUP", raising=False)
    else:
        monkeypatch.setenv("AGENT_TEAM_SERVER_LINEUP", str(lineup))
    monkeypatch.setenv("TEAM_REX", "rex")
    loader = importlib.machinery.SourceFileLoader("rex_server_orchestra", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    calls = []
    if not fake:
        return module, calls

    def run(argv, input_text=None, timeout=40):
        calls.append(argv)
        command = argv[-1]
        if command.endswith("rex-start-agents --names"):
            return "orchestrator\nagent1"
        if command.endswith("rex-start-agents --board-url"):
            return "http://server.example:8897/"
        if command.endswith("rex-start-agents --workspace"):
            return "server"
        if "rex-start-agents --refresh-routing" in command:
            return ""
        raise AssertionError(f"unexpected call: {argv}")

    rex = []  # every call to the Rex CLI

    def rex_run(*args, server=None, check=True):
        rex.append((args, server))
        return ""

    def rex_json(*args, server=None):
        rex.append((args, server))
        if args[0] == "hosts":
            return {"hosts": [{"host": {"label": h, "endpoints": [f"ssh://{h}"]}} for h in hosts]}
        if args[:2] == ("client", "ls"):
            return {"clients": [{"client_id": "client:cli", "info": {"kind": "cli"}},
                                {"client_id": "client:app", "info": {"kind": "app"}}]}
        raise AssertionError(f"unexpected rex call: {args}")

    monkeypatch.setattr(module, "run", run)
    monkeypatch.setattr(rexcli, "run", rex_run)
    monkeypatch.setattr(rexcli, "run_json", rex_json)
    monkeypatch.setattr(rexcli, "sessions", lambda server=None: [{"session_id": SESSION, "label": "server"}])
    monkeypatch.setattr(rexcli, "find_session",
                        lambda label, server=None: {"session_id": SESSION, "label": label}
                        if label == "server" else None)
    opened = []
    monkeypatch.setattr(rexcli, "open_url", lambda url: opened.append(url) or not refused)
    asked = []

    def subprocess_run(argv, **kw):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 1 if refused else 0, "", "")

    monkeypatch.setattr(module.subprocess, "run", subprocess_run)
    module.rex, module.opened, module.asked = rex, opened, asked
    return module, calls


def test_check_tests_both_routes_and_starts_nothing_on_the_server(monkeypatch, capsys):
    module, calls = load(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra", "--check"])
    module.main()
    sent = [argv[-1] for argv in calls]
    assert not any("--refresh-routing" in c for c in sent), sent
    assert module.opened == [] and module.asked == []
    assert not any(args[0] == "hosts" and args[1:2] == ("add",) for args, _ in module.rex)
    out = capsys.readouterr().out
    assert "2 seats" in out and "nothing was started" in out
    assert "rex host server: known, reachable" in out
    assert "board: http://server.example:8897/" in out


def test_check_says_when_the_rex_host_is_not_known_yet(monkeypatch, capsys):
    module, calls = load(monkeypatch, hosts=())
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra", "--check"])
    module.main()
    assert "not known yet" in capsys.readouterr().out
    assert not any(args[:2] == ("hosts", "add") for args, _ in module.rex)


def test_check_says_so_when_the_server_lineup_has_no_orchestrator(monkeypatch):
    module, calls = load(monkeypatch)
    monkeypatch.setattr(module, "run", lambda argv, input_text=None, timeout=40: "agent1\nagent2")
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra", "--check"])
    with pytest.raises(RuntimeError, match="orchestrator"):
        module.main()


def test_a_host_lineup_is_passed_to_every_server_script(monkeypatch, tmp_path, capsys):
    lineup = tmp_path / "mine.json"
    lineup.write_text(json.dumps({"lineup": "mine", "ssh_host": "box",
                                  "host_lineup": "~/lineups/my server.json"}))
    module, calls = load(monkeypatch, lineup, hosts=("box",))
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra", "--check"])
    module.main()
    assert {argv[-2] for argv in calls} == {"box"}
    assert all(argv[-1].startswith("AGENT_TEAM_SERVER_LINEUP='~/lineups/my server.json' ")
               for argv in calls)


def test_the_team_is_started_on_the_server_then_shown_in_the_app_with_its_board(monkeypatch, capsys):
    module, calls = load(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra"])
    module.main()
    sent = [argv[-1] for argv in calls]
    start = next(c for c in sent if "--refresh-routing" in c)
    assert start.endswith("rex-start-agents --refresh-routing --missing-only")
    # the app is asked for the session, on the server's host, by its one app client
    select = module.asked[0]
    assert select[-5:] == ["-C", "client:app", "do", "session.select", f"session_id={SESSION}"]
    assert select[-7:-5] == ["-S", "server"]
    assert module.opened == ["http://server.example:8897/"]
    out = capsys.readouterr().out
    assert f"showing session server ({SESSION}) in the Rex app" in out
    assert "board: http://server.example:8897/" in out


def test_a_directory_starts_seats_there_and_a_missing_host_is_added(monkeypatch):
    module, calls = load(monkeypatch, hosts=())
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra", "--directory", "/srv/my repo"])
    module.main()
    start = next(argv[-1] for argv in calls if "--refresh-routing" in argv[-1])
    assert start.endswith("rex-start-agents --refresh-routing '/srv/my repo'")
    assert (("hosts", "add", "server", "ssh://server"), None) in module.rex


def test_a_refusing_app_gets_the_manual_step_and_the_board_url(monkeypatch, capsys):
    module, calls = load(monkeypatch, refused=True)
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra"])
    module.main()
    captured = capsys.readouterr()
    assert "open the Rex app and choose session 'server' on host server" in captured.out
    assert "Remote Control" in captured.out
    assert "board: http://server.example:8897/" in captured.out
    assert "open http://server.example:8897/ yourself" in captured.err


def test_no_single_app_means_the_manual_step(monkeypatch, capsys):
    module, calls = load(monkeypatch)
    plain = rexcli.run_json
    monkeypatch.setattr(rexcli, "run_json", lambda *a, server=None: (
        {"clients": [{"client_id": "client:cli", "info": {"kind": "cli"}}]} if a[:2] == ("client", "ls")
        else plain(*a, server=server)))
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra"])
    module.main()
    assert module.asked == []
    assert "open the Rex app and choose session" in capsys.readouterr().out


def test_a_session_the_server_did_not_make_is_an_error(monkeypatch):
    module, calls = load(monkeypatch)
    monkeypatch.setattr(rexcli, "find_session", lambda label, server=None: None)
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra"])
    with pytest.raises(RuntimeError, match="not on host server"):
        module.main()


def ssh_exits(monkeypatch, code, stderr):
    """Every command the script starts exits CODE with STDERR, as /usr/bin/ssh would."""
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, code, "", stderr))


def test_an_unreachable_ssh_host_says_where_it_comes_from_and_how_to_fix_it(monkeypatch):
    module, _ = load(monkeypatch, fake=False)
    ssh_exits(monkeypatch, 255, "ssh: Could not resolve hostname server: nodename nor servname provided")
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra", "--check"])
    with pytest.raises(RuntimeError) as error:
        module.main()
    message = str(error.value)
    assert "Could not resolve hostname server" in message
    assert "ssh_host" in message and "lineups/server.json" in message
    assert "Host server" in message and "~/.ssh/config" in message
    assert "AGENT_TEAM_SERVER_LINEUP" in message


def test_a_failing_server_script_gets_no_ssh_advice(monkeypatch):
    module, _ = load(monkeypatch, fake=False)
    ssh_exits(monkeypatch, 1, "is Postgres set up? run launch/server --setup-db")
    monkeypatch.setattr(sys, "argv", ["rex-server-orchestra", "--check"])
    with pytest.raises(RuntimeError) as error:
        module.main()
    assert str(error.value) == "is Postgres set up? run launch/server --setup-db"
