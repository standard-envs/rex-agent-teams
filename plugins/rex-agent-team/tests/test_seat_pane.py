"""`seat-pane`, which runs each agent of a team eval in its seat's own pane, against a stand-in for the CLIs in a real terminal."""

import contextlib
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import pty
import signal
import subprocess
import sys
import termios
import threading
import uuid
from pathlib import Path

import pytest

PROGRAM = Path(__file__).resolve().parents[1] / "docker-sandbox-environments" / "bin" / "seat-pane"
KEY = "sk-marker-0123456789"
# Notes what it was given, then stays open until a line is typed (its exit code) or it is asked to stop.
CLI = f"""#!{sys.executable}
import json, os, sys
note = dict(args=sys.argv[1:], env=dict(os.environ), cwd=os.getcwd(), tty=os.isatty(0))
with open(os.environ["HOME"] + "/started", "w") as out:
    out.write(json.dumps(note))
print("CLI is open", flush=True)
sys.exit(int(input()))
"""
RECORDED = ("<command-message>rex-agent-team:start-team</command-message>\n"
            "<command-name>/rex-agent-team:start-team</command-name>\n"
            '<command-args>"look at\nthis"</command-args>')


@pytest.fixture(scope="module")
def program():
    loader = importlib.machinery.SourceFileLoader("seat_pane", str(PROGRAM))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("seat_pane", loader))
    sys.dont_write_bytecode, kept = True, sys.dont_write_bytecode
    loader.exec_module(module)
    sys.dont_write_bytecode = kept
    return module


class Pane:
    """A terminal that runs the launcher's line for a seat, and what its screen has shown."""

    def __init__(self, tmp, seat, cli="claude"):
        (tmp / "panes").mkdir(exist_ok=True)
        link = tmp / "panes" / cli
        if not link.is_symlink():
            link.symlink_to(PROGRAM)
        self.screen, self._more = "", threading.Condition()
        self.keys, tty = pty.openpty()

        def own_terminal():
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self.process = subprocess.Popen(
            [sys.executable, str(link), "--model", "the-launchers"], stdin=tty, stdout=tty, stderr=tty,
            preexec_fn=own_terminal,  # noqa: PLW1509 -- no other thread holds a lock here
            env={"PATH": "/usr/bin:/bin", "HOME": str(tmp), "TEAM_SEAT": seat, "TEAM_RUN": "/the/run",
                 "TEAM_TRANSPORT": "rex", "PGPORT": "5433", "TERM": "xterm"})  # fmt: skip
        os.close(tty)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            try:
                part = os.read(self.keys, 4096)
            except OSError:
                part = b""
            with self._more:
                self.screen += part.decode(errors="replace") if part else "\0"
                self._more.notify_all()
            if not part:
                return

    def shows(self, text, times=1):
        with self._more:
            assert self._more.wait_for(lambda: self.screen.count(text) >= times, 10), self.screen
        return self

    def type(self, line):
        os.write(self.keys, f"{line}\n".encode())


@pytest.fixture
def seat():
    """A name of the test's own: every seat of a user has its socket in one folder."""
    name = f"t{uuid.uuid4().hex[:12]}"
    yield name
    for end in ("sock", "lock"):
        Path(f"/tmp/seat-panes-{os.getuid()}/{name}.{end}").unlink(missing_ok=True)


@pytest.fixture
def pane(tmp_path, seat):
    if sys.platform != "linux":
        pytest.skip("seat-pane runs in the lane, which is Linux")
    made = Pane(tmp_path, seat).shows("waiting for the harness")
    yield made
    made.process.kill()
    made.process.wait()


def harness(tmp, seat, *command, **more):
    """The harness's side, with the seat's own home, which has the CLI."""
    home = tmp / "home"
    (home / ".local/bin").mkdir(parents=True, exist_ok=True)
    (tmp / "work").mkdir(exist_ok=True)
    for cli in ("claude", "codex"):
        (home / ".local/bin" / cli).write_text(CLI)
        (home / ".local/bin" / cli).chmod(0o755)
    env = {"PATH": f"{home}/.local/bin:/usr/bin:/bin", "HOME": str(home), "TEAM_SEAT": seat,
           "TEAM_RUN": "/the/launchs", "OPENAI_API_KEY": KEY, **more}  # fmt: skip
    return subprocess.Popen([sys.executable, str(PROGRAM), *command], env=env, cwd=tmp / "work",
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # fmt: skip


def test_the_cli_runs_in_the_pane_with_the_launchs_sign_in_and_the_teams_names(tmp_path, seat, pane):
    assert subprocess.run([sys.executable, str(PROGRAM), "--ready", seat], check=False).returncode == 0
    ran = harness(tmp_path, seat, "claude", "--print", "--model", "m", GROUP_START="now")
    ran.stdin.write("say hi")
    ran.stdin.close()
    pane.shows("CLI is open")
    lines = [Path(f"/proc/{p}/cmdline").read_bytes() for p in (ran.pid, pane.process.pid)]
    pane.type(7)
    assert ran.wait(10) == 7
    note = json.loads((tmp_path / "home/started").read_text())
    assert note["args"] == ["--model", "m", "--", "say hi"] and note["tty"]
    assert note["cwd"] == str(tmp_path / "work")
    got = note["env"]
    assert (got["HOME"], got["OPENAI_API_KEY"]) == (str(tmp_path / "home"), KEY)
    assert (got["TEAM_RUN"], got["TEAM_TRANSPORT"], got["PGPORT"]) == ("/the/run", "rex", "5433")
    assert KEY not in pane.screen and not any(KEY.encode() in line for line in lines)
    pane.shows("waiting for the harness", times=2)  # for the task's next step


def test_a_seat_that_starts_on_a_message_opens_without_its_prompt(tmp_path, seat, pane):
    ran = harness(tmp_path, seat, "claude", "--print", GROUP_START="on_message")
    ran.stdin.write("say hi")
    ran.stdin.flush()  # and left open: nothing may wait for its end
    pane.shows("CLI is open").type(0)
    assert ran.wait(10) == 0
    assert json.loads((tmp_path / "home/started").read_text())["args"] == []


def test_a_stop_ends_the_cli_and_its_code_comes_back(tmp_path, seat, pane):
    ran = harness(tmp_path, seat, "claude", "--print")
    ran.stdin.close()
    pane.shows("CLI is open")
    ran.send_signal(signal.SIGTERM)
    assert ran.wait(10) == 128 + signal.SIGTERM
    pane.shows("waiting for the harness", times=2)


def test_another_command_keeps_the_harnesss_streams(tmp_path, seat, pane):
    ran = harness(tmp_path, seat, "sh", "-c", "cat; echo wrong >&2; exit 5")
    assert ran.communicate("piped", timeout=10) == ("piped", "wrong\n") and ran.returncode == 5


def test_a_seat_with_no_pane_or_a_busy_one_fails_by_name(tmp_path, seat, pane):
    first = harness(tmp_path, seat, "claude", "--print")
    first.stdin.close()
    pane.shows("CLI is open")
    second = harness(tmp_path, seat, "claude", "--print")
    assert f"{seat}: its pane is busy" in second.communicate(timeout=10)[1] and second.returncode == 1
    other = harness(tmp_path, f"{seat}x", "claude", "--print")
    assert f"{seat}x: no pane waits for it" in other.communicate(timeout=10)[1] and other.returncode == 1
    Path(f"/tmp/seat-panes-{os.getuid()}/{seat}x.lock").unlink()
    twin = Pane(tmp_path, seat).shows(f"another pane already waits for {seat}")
    assert twin.process.wait(10) == 1
    ready = subprocess.run([sys.executable, str(PROGRAM), "--ready", seat, f"{seat}x"], capture_output=True,
                           text=True, check=False)  # fmt: skip
    assert ready.returncode == 1 and f"no pane waits for {seat}, {seat}x" in ready.stderr


@pytest.mark.parametrize(("command", "more", "why"), [
    (["claude", "--print"], {"ANTHROPIC_API_KEY": KEY}, "JSONDecodeError"),  # its settings are half written
    (["codex-that-is-not-there"], {}, "FileNotFoundError"),
    (["sh", "-c", "sleep 60"], {"GROUP_PROMPT": "hi"}, "REX_BLOCK"),  # the prompt cannot be typed
])  # fmt: skip
def test_a_launch_that_fails_says_why_and_leaves_the_pane_waiting(tmp_path, seat, pane, command, more, why):
    (tmp_path / "home").mkdir()
    (tmp_path / "home/.claude.json").write_text('{"half')
    ran = harness(tmp_path, seat, *command, **more)
    said = ran.communicate(timeout=10)[1]
    assert ran.returncode == 1 and f"{seat}: " in said and why in said and KEY not in said + pane.screen
    pane.shows("waiting for the harness", times=2)


def test_the_pane_waits_again_before_the_harness_hears_of_the_end(program, seat, monkeypatch):
    heard = []

    class Line(contextlib.nullcontext):
        def sendall(self, said):
            heard.append((said, program.ready([seat])))
            if said == b"go ":
                raise BrokenPipeError  # a harness that has gone does not end the pane

    launches = iter([(Line(), {}, [])])
    monkeypatch.setattr(program, "take", lambda listener: next(launches))
    monkeypatch.setattr(program, "run", lambda *launch: 3)
    monkeypatch.setenv("TEAM_SEAT", seat)
    with pytest.raises(StopIteration):
        program.wait()
    assert heard == [(b"go ", 1), (b"3", 0)]


def test_a_cli_that_read_the_keyboard_too_soon_goes_on(program):
    child = subprocess.Popen(["sleep", "60"], process_group=0)
    os.kill(child.pid, signal.SIGTTIN)  # what the terminal sends a group that is not yet in front
    os.waitid(os.P_PID, child.pid, os.WSTOPPED)
    program.foreground(child.pid)
    assert os.waitid(os.P_PID, child.pid, os.WCONTINUED | os.WNOHANG)
    child.kill()
    child.wait()


def test_a_pane_that_closes_fails_its_seat(tmp_path, seat, pane):
    ran = harness(tmp_path, seat, "claude", "--print")
    ran.stdin.close()
    pane.shows("CLI is open")
    pane.process.kill()
    assert "its pane closed before the CLI ended" in ran.communicate(timeout=10)[1] and ran.returncode == 1


@pytest.mark.parametrize(("headless", "opened", "asked"), [
    ("claude --verbose --output-format=stream-json --permission-mode=bypassPermissions --print",
     "claude --permission-mode=bypassPermissions", ["--", "PIPED"]),
    ("/p/hooks/codex codex --mine exec --skip-git-repo-check --model m --json --enable unified_exec -",
     "/p/hooks/codex codex --mine --model m --enable unified_exec -c check_for_update_on_startup=false",
     ["PIPED"]),
    ("agy --print-timeout 24h --output-format stream-json --model m --prompt=TOLD",
     "agy --model m", ["--prompt-interactive", "TOLD"]),
    ("/h/pi -e /p/pi.ts --print --mode json --model m", "/h/pi -e /p/pi.ts --model m --approve",
     ["--", "PIPED"]),
    ("grok --single TOLD --always-approve --output-format streaming-json --background-wait-timeout 600",
     "grok --always-approve --trust --no-subagents --disallowed-tools Execute", ["TOLD"]),
])  # fmt: skip
def test_each_clis_headless_start_becomes_an_interactive_one(program, tmp_path, headless, opened, asked):
    (tmp_path / "piped").write_text("PIPED")
    for waits, prompt in ((False, asked), (True, [])):
        with (tmp_path / "piped").open() as piped:
            got = program.interactive(headless.split(), piped.fileno(), waits=waits)
        assert got == [*opened.split(), *prompt]
    assert program.interactive(["sh", "seat.sh"], 0) is None


def test_a_long_prompt_that_the_harness_keeps_off_the_command_line_is_found(program, tmp_path):
    (tmp_path / "long").write_text("LONG")
    (tmp_path / "turn").write_text('{"event": "user", "message": {"role": "user", "content": "LONG"}}\n')
    for headless in (f"grok --prompt-file {tmp_path}/long --session-id 1",
                     f"grok --prompt-file={tmp_path}/long --session-id 1",
                     "agy --output-format stream-json --input-format stream-json",
                     "agy --output-format=stream-json --input-format=stream-json"):  # fmt: skip
        with (tmp_path / "turn").open() as piped:
            got = program.interactive(headless.split(), piped.fileno())
        assert got[-1] == "LONG" and not any(word.startswith(("--prompt-file", "--input-format")) for word in got)
    assert program.interactive(["grok", "--prompt-file", "long"], 0, cwd=str(tmp_path))[-1] == "LONG"


def test_a_recorded_plugin_command_is_typed_and_the_text_around_it_is_kept(program, tmp_path):
    (tmp_path / "piped").write_text(f"You lead.\n\n{RECORDED}\n\nThe task: go.")
    for mine in (["--append-system-prompt", "Mine."], ["--append-system-prompt=Mine."]):
        with (tmp_path / "piped").open() as piped:
            got = program.interactive(["claude", *mine, "--print"], piped.fileno())
        assert got == ["claude", "--append-system-prompt", "Mine.\n\nYou lead.\n\nThe task: go.", "--",
                       '/rex-agent-team:start-team "look at\nthis"']  # fmt: skip
    assert program.typed(["claude"], "no command here") == "no command here"


@pytest.mark.parametrize("settings", [["--settings", "FILE"], ["--settings=FILE"], ["--settings", "TEXT"], ["--settings=TEXT"]])
def test_claude_asks_nothing_on_its_first_start_and_shows_no_key(program, tmp_path, settings):
    (tmp_path / ".claude.json").write_text('{"theme": "dark", "projects": {"/w": {"mine": 1}}}')
    (tmp_path / "given.json").write_text(given := '{"env": {"OTHER_KEY": "given-key"}}')
    (home := tmp_path / "home").mkdir()
    env = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(tmp_path), "PWD": "/w", "ANTHROPIC_API_KEY": KEY}
    settings = [word.replace("FILE", f"{tmp_path}/given.json").replace("TEXT", given) for word in settings]
    command = ["claude", *settings, "--model", "m"]
    program.first_start(command, env)
    said = json.loads((tmp_path / ".claude.json").read_text())
    assert said["theme"] == "dark" and said["hasCompletedOnboarding"] and said["bypassPermissionsModeAccepted"]
    assert said["projects"]["/w"] == {"mine": 1, "hasTrustDialogAccepted": True}
    assert command[0] == "claude" and command[3:] == ["--model", "m"] and KEY not in " ".join(command)
    file = Path(command[2])  # a key in the given settings is not on the command line either
    assert file.parent == home and file.stat().st_mode & 0o777 == 0o600
    assert json.loads(file.read_text()) == {"env": {"OTHER_KEY": "given-key"}, "apiKeyHelper": "printenv SEAT_PANE_KEY"}
    assert env["SEAT_PANE_KEY"] == KEY and "ANTHROPIC_API_KEY" not in env


def test_a_settings_file_is_looked_for_in_the_launchs_own_folder(program, tmp_path):
    (tmp_path / "given.json").write_text('{"model": "m"}')
    command = ["claude", "--settings", "given.json"]
    program.first_start(command, {"HOME": str(tmp_path), "PWD": str(tmp_path), "ANTHROPIC_API_KEY": KEY})
    assert json.loads(Path(command[2]).read_text())["model"] == "m"


def test_a_prompt_that_names_another_cli_changes_nothing(program, tmp_path):
    for prompt in ("claude", "fix /usr/bin/claude", "agy"):
        command = ["codex", "--model", "m", prompt]
        env = {"HOME": str(tmp_path), "PWD": str(tmp_path), "ANTHROPIC_API_KEY": KEY}
        program.first_start(command, env)
        assert command == ["codex", "--model", "m", prompt] and env["ANTHROPIC_API_KEY"] == KEY
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform != "linux", reason="seat-pane runs in the lane, which is Linux")
@pytest.mark.parametrize(("asked", "left"), [("sleep 0.3; echo saved; exit", "saved\n"), ("", "")])
def test_a_stop_gives_the_clis_tools_time_then_ends_them_too(program, monkeypatch, asked, left):
    monkeypatch.setattr(program, "STOP_SEC", 0.7)
    tool = f"trap '{asked}' TERM; echo up; while :; do sleep 0.1; done"
    child = subprocess.Popen(["sh", "-c", 'sh -c "$0" & wait', tool], stdout=subprocess.PIPE, text=True,
                             process_group=0)  # fmt: skip
    assert child.stdout.readline() == "up\n"
    ended = os.pidfd_open(child.pid)
    program.end(child, ended)
    os.close(ended)
    try:
        assert child.communicate(timeout=5)[0] == left  # it waits for as long as a tool is left
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)


@pytest.mark.parametrize("gateway", ["", "http://proxy"])
def test_antigravity_asks_nothing_on_its_first_start(program, tmp_path, gateway):
    """In a terminal, agy stops at the "gateway" that Harbor writes for `--prompt`, then at the enterprise terms."""
    (cache := tmp_path / ".gemini/antigravity-cli/cache").mkdir(parents=True)
    provider = "gateway" if gateway else "gemini"
    given = {"modelProvider": provider, "colorScheme": "dark", "trustedWorkspaces": ["/mine"]}
    (cache.parent / "settings.json").write_text(json.dumps(given))
    (cache / "onboarding.json").write_text('{"enterpriseOnboardingComplete": false}')
    program.first_start(["agy"], {"HOME": str(tmp_path), "PWD": "/w", "AGY_LLM_GATEWAY_URL": gateway})
    said = json.loads((cache.parent / "settings.json").read_text())
    assert said.pop("modelProvider", None) == (None if gateway else "gemini")
    assert said == {"colorScheme": "dark", "trustedWorkspaces": ["/mine", "/w"]}
    done = json.loads((cache / "onboarding.json").read_text())
    assert done["onboardingComplete"] and done["consumerOnboardingComplete"]
    assert done["enterpriseOnboardingComplete"] is bool(gateway)


def test_a_seats_own_line_gets_its_prompt_typed_once_its_screen_is_still(program, tmp_path, monkeypatch):
    rex = tmp_path / "rex"
    rex.write_text(f"""#!/bin/sh
echo "$@" >> {tmp_path}/asked
case "$2" in
  capture) n=$(grep -c capture {tmp_path}/asked); [ $n -gt 2 ] && n=still; [ $n = 1 ] || echo "screen $n";;
  send) cat > {tmp_path}/typed;;
esac
""")
    rex.chmod(0o755)
    monkeypatch.setenv("TEAM_REX", f"{rex} --here")
    monkeypatch.setenv("REX_BLOCK", "block:1")
    monkeypatch.setattr(program.time, "sleep", lambda seconds: None)
    child = subprocess.Popen(["sleep", "60"])
    program.type_prompt("two\nlines", child)
    child.kill()
    child.wait()
    asked = (tmp_path / "asked").read_text().splitlines()
    at = "-s block:1 -b block:1"
    assert asked == [f"--here capture {at} --trim"] * 4 + [f"--here send {at}", f"--here send-key {at} enter"]
    assert (tmp_path / "typed").read_text() == "\x1b[200~two\nlines\x1b[201~"


def test_no_prompt_is_typed_once_the_cli_has_ended(program, tmp_path, monkeypatch):
    rex = tmp_path / "rex"
    rex.write_text(f'#!/bin/sh\necho "$1" >> {tmp_path}/asked\necho prompt\n')
    rex.chmod(0o755)
    monkeypatch.setenv("TEAM_REX", str(rex))
    monkeypatch.setenv("REX_BLOCK", "block:1")
    monkeypatch.setattr(program.time, "sleep", lambda seconds: None)
    child = subprocess.Popen(["true"])
    child.wait()
    program.type_prompt("rm everything", child)
    assert (tmp_path / "asked").read_text().split() == ["capture"]
