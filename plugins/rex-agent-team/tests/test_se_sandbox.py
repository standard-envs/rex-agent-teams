"""Service sandbox staging and lane hooks."""

import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tarfile
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_lane import NO_SLACK, single_list_pack

HERE = Path(__file__).resolve().parents[1] / "docker-sandbox-environments"


@pytest.mark.parametrize("reply", [204, 404])
def test_lane_start_reports_the_ports_of_the_board_and_the_live_view(tmp_path, reply):
    start = (HERE / "bin/lane-start").read_text()
    step = start[start.index("port=$((20000"):start.index("# LANE_WITHOUT:")]
    received = []

    class Relay(BaseHTTPRequestHandler):
        timeout = 1

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, self.headers["Content-Type"], json.loads(body)))
            self.send_response(reply)
            self.end_headers()

    def launch(relay_port, service):
        script = step.replace("http://127.0.0.1:7070/", f"http://127.0.0.1:{relay_port}/")
        env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "http_proxy": "http://127.0.0.1:1"}
        if service:
            env["SE_NAME"] = "lane-a"
        result = subprocess.run(
            ["bash", "-c", "set -euo pipefail\nlane=lane-a\n" + script + '\necho "$port"'],
            env=env, check=True, capture_output=True, text=True, timeout=3,
        )
        assert result.stdout == "26592\n" and result.stderr == ""
        assert 'export LANE_VIEW=http://127.0.0.1:16592/' in (tmp_path / ".lane-env").read_text().splitlines()  # for every seat

    with ThreadingHTTPServer(("127.0.0.1", 0), Relay) as relay:
        thread = threading.Thread(target=relay.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            launch(relay.server_port, service=False)
            assert received == []
            launch(relay.server_port, service=True)
            named = [{"name": "Board", "port": 26592}, {"name": "Live view", "port": 16592}]
            assert received == [("/ports", "application/json", body) for body in named]
        finally:
            relay.shutdown()
            thread.join(timeout=1)

    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        launch(closed.getsockname()[1], service=True)


def test_stage_writes_context_without_building_or_including_credentials(tmp_path):
    """Staging creates a context without invoking Docker or copying the supplied key."""
    commands = tmp_path / "bin"
    commands.mkdir()
    docker = commands / "docker"
    docker.write_text('#!/bin/bash\ntouch "$HOME/docker-called"\n')
    docker.chmod(0o755)
    stage = tmp_path / "stage"
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{commands}:{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
        "LANE_SETUP": "printf '%s' 'hello world'",
        "ANTHROPIC_API_KEY": "credential-marker-123",
    }
    result = subprocess.run([HERE / "build", "stage", stage], check=False, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "docker-called").exists()
    assert (stage / "se.toml").is_file()
    image = tomllib.loads((stage / "se.toml").read_text())["sandbox"]["dockerfile"]
    dockerfile = (stage / image).read_text()
    assert dockerfile.startswith((HERE / "portable-base.dockerfile").read_text())
    assert "FROM portable-base AS lane\n" in dockerfile
    assert "ARG BASE_IMAGE=" not in dockerfile and "FROM ${BASE_IMAGE}" not in dockerfile
    assert dockerfile.split("FROM ")[-1].startswith("lane AS sandbox\n")
    assert (stage / "bin/lane-pack").is_file()
    lane_env = (stage / "lane.env").read_text()
    assert "LANE_SETUP=" in lane_env
    assert "credential-marker-123" not in lane_env


def test_stage_leaves_no_copied_folder_empty(tmp_path):
    """The service is sent files only, so a folder the image copies must hold one."""
    stage = tmp_path / "stage"
    subprocess.run([str(HERE / "build"), "stage", str(stage)], check=True, capture_output=True, text=True)
    copied = re.findall(r"^COPY (?!--from)(?:--\S+ )*(\S+) ", (stage / "lane.dockerfile").read_text(), re.M)
    assert "plugins/" in copied and "bin/" in copied
    sent = [str(p.relative_to(stage)) for p in stage.rglob("*") if p.is_file()]
    assert [c for c in copied if not any(s == c or s.startswith(c.rstrip("/") + "/") for s in sent)] == []


@pytest.mark.parametrize("roster", [None, "b"])
def test_stage_names_the_roster_in_the_start_command_and_sends_every_roster(tmp_path, roster):
    """A trigger's form shows the setup's start command, so the roster is chosen there by name."""
    stage = tmp_path / "stage"
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path)} | ({"LANE_ROSTER": roster} if roster else {})
    subprocess.run([HERE / "build", "stage", stage], check=True, env=env, capture_output=True, text=True)
    command = tomllib.loads((stage / "se.toml").read_text())["sandbox"]["start"]["command"]
    assert command == ("LANE_ROSTER=b " if roster else "") + "lane-start {name} # $SE_PROMPT"
    assert {p.name for p in (HERE / "rosters").glob("*.json")} == {p.name for p in (stage / "rosters").iterdir()}


def test_a_setting_in_front_of_the_start_command_wins_over_the_staged_one(tmp_path):
    stage = tmp_path / "stage"
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path), "LANE_WITHOUT": "astra"}
    subprocess.run([HERE / "build", "stage", stage], check=True, env=env, capture_output=True, text=True)
    for said, used in [({}, "astra"), ({"LANE_WITHOUT": "opus"}, "opus"), ({"LANE_WITHOUT": ""}, "")]:
        run = subprocess.run(["bash", "-c", '. "$1"; printenv LANE_WITHOUT', "bash", stage / "lane.env"],
                             env={"PATH": os.environ["PATH"]} | said, capture_output=True, text=True, check=True)
        assert run.stdout == used + "\n"


def test_stage_quotes_repo_and_settings_without_executing_them(tmp_path):
    """Quotes and shell metacharacters survive staging as data."""
    stage = tmp_path / "stage"
    repo = 'example/repo "quoted" \\path'
    setup = 'echo "hi"; $(touch unexpected)'
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ["PATH"],
        "TMPDIR": str(tmp_path),
        "LANE_REPO": repo,
        "LANE_SETUP": setup,
    }
    result = subprocess.run([HERE / "build", "stage", stage], check=False, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    manifest = tomllib.loads((stage / "se.toml").read_text())
    assert manifest["sandbox"]["repo"] == repo
    loaded = subprocess.run(
        ["bash", "-c", '. "$1"; printf %s "$LANE_SETUP"', "bash", stage / "lane.env"],
        check=False, cwd=tmp_path, env=env, text=True, capture_output=True,
    )
    assert loaded.returncode == 0
    assert loaded.stdout == setup
    assert not (tmp_path / "unexpected").exists()


@pytest.mark.parametrize("tailnet", [None, 'team"\\example'])
def test_stage_tailnet_is_opt_in_and_quoted(tmp_path, tailnet):
    """The staged setup requests a tailnet only when the caller supplies one."""
    stage = tmp_path / "stage"
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path)}
    if tailnet is not None:
        env["LANE_TAILNET"] = tailnet
    result = subprocess.run([HERE / "build", "stage", stage], check=False, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    access = tomllib.loads((stage / "se.toml").read_text())["sandbox"]["access"]
    assert access.get("tailnet") == tailnet


@pytest.mark.parametrize(("asked", "servers"), [(None, ["linear"]), ("", ["linear"]), ("linear, cloudflare", ["linear", "cloudflare"]), ('a"]\nx = ["b', ['a"]\nx', "=", '["b'])])
def test_stage_names_the_mcp_servers_of_one_lane(tmp_path, asked, servers):
    """LANE_MCP replaces the manifest's servers as data, and an unset or empty one keeps them."""
    stage = tmp_path / "stage"
    env = {k: v for k, v in os.environ.items() if k != "LANE_MCP"} | NO_SLACK | ({} if asked is None else {"LANE_MCP": asked})
    subprocess.run([HERE / "build", "stage", stage], check=True, env=env, text=True, capture_output=True)
    sandbox = tomllib.loads((stage / "se.toml").read_text())["sandbox"]
    assert sandbox["access"]["mcp"] == servers and sandbox["access"]["secrets"] == ["GITHUB", "ANTHROPIC_PROXY"]
    assert sorted(p.name for p in stage.glob("se.toml*")) == ["se.toml"]


def test_the_documented_command_sends_the_service_the_token_as_the_scripts_read_it(tmp_path):
    """docs/slack.md: quotes around the value in .env are not part of the token."""
    (command,) = re.findall(r"`([^`]*se sandbox secret set-custom[^`]*)`", (HERE.parent / "docs/slack.md").read_text())
    (tmp_path / ".env").write_text("LANE_SLACK_TOKEN='xoxb-made-up'  # the bot's\n")
    (tmp_path / "se").write_text('#!/bin/bash\nprintf "%s\\n" "$*"\ncat\n')
    (tmp_path / "se").chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}"}
    run = subprocess.run(["bash", "-c", command.replace("\\|", "|")], cwd=tmp_path, env=env, text=True, capture_output=True, check=True)
    assert run.stdout == "sandbox secret set-custom --env TEAM_SLACK_TOKEN --host slack.com\nxoxb-made-up"


@pytest.mark.parametrize("names", [(), ("LANE_SLACK_TOKEN",), ("LANE_SLACK_TOKEN", "LANE_SLACK_USER")])
def test_stage_gives_a_lane_its_slack_bot_when_both_settings_are_there(tmp_path, names):
    """The service holds the token: the staged files name the secret and the person, never its value."""
    given = {name: f"{name}-{os.urandom(4).hex()}" for name in names}  # in no file the stage copies, as these tests are
    stage = tmp_path / "stage"
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path)} | NO_SLACK | given
    subprocess.run([HERE / "build", "stage", stage], check=True, env=env, text=True, capture_output=True)
    on = len(given) == 2
    access = tomllib.loads((stage / "se.toml").read_text())["sandbox"]["access"]
    assert access["secrets"] == ["GITHUB", "ANTHROPIC_PROXY"] + ["TEAM_SLACK_TOKEN"] * on and access["mcp"] == ["linear"]
    said = subprocess.run(["bash", "-c", '. "$1"; printf %s "${TEAM_SLACK_USER-none}"', "bash", stage / "lane.env"], env=env, text=True, capture_output=True, check=True).stdout
    assert said == (given["LANE_SLACK_USER"] if on else "none")
    if given:
        token = given["LANE_SLACK_TOKEN"].encode()
        assert not [p for p in stage.rglob("*") if p.is_file() and token in p.read_bytes()]
    assert sorted(p.name for p in stage.glob("se.toml*")) == ["se.toml"]


def test_stage_takes_your_scripts_and_nothing_else_of_local(tmp_path):
    """The service gets local/bin, links followed, and none of the folders and files that can hold a login."""
    here = tmp_path / "lane"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env"))
    local_home = here / "local/home"
    local_home.mkdir(parents=True)
    (local_home / ".credentials.json").write_text("private-marker-456")
    for private in ("etc/codex/config.toml", "plugins/mine/notes", "auth-admin.json", "secrets", "sign-in"):
        (here / "local" / private).parent.mkdir(parents=True, exist_ok=True)
        (here / "local" / private).write_text("private-marker-456")
    (here / "local/bin").mkdir()
    (here / "local/bin/lane-review").write_text("#!/bin/sh\necho mine\n")
    (here / "local/bin/lane-review").chmod(0o755)
    (tmp_path / "elsewhere").write_text("#!/bin/sh\necho linked\n")
    (here / "local/bin/lane-setup").symlink_to(tmp_path / "elsewhere")
    commands = tmp_path / "bin"
    commands.mkdir()
    git = commands / "git"
    git.write_text('#!/bin/bash\ncase "$*" in *archive*) tar -cf - -T /dev/null;; *remote*) exit 1;; *) echo abc;; esac\n')
    git.chmod(0o755)
    stage = tmp_path / "stage"
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)}
    result = subprocess.run([here / "build", "stage", stage], check=False, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert (stage / "bin/lane-review").read_text() == "#!/bin/sh\necho mine\n" and os.access(stage / "bin/lane-review", os.X_OK)
    assert (stage / "bin/lane-setup").read_text() == "#!/bin/sh\necho linked\n" and not (stage / "bin/lane-setup").is_symlink()
    assert [p for p in stage.rglob("*") if p.is_file() and b"private-marker-456" in p.read_bytes()] == []


def test_stage_rejects_nonempty_directory_before_changing_it(tmp_path):
    """Repeating a stage leaves its existing context untouched and says why."""
    stage = tmp_path / "stage"
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path)}
    first = subprocess.run([HERE / "build", "stage", stage], check=False, env=env, text=True, capture_output=True)
    assert first.returncode == 0, first.stderr
    marker = stage / "marker"
    marker.write_text("preserve me")
    lane_json = stage / "lane.json"
    lane_json.write_text('{"marker": "preserve"}')
    second = subprocess.run([HERE / "build", "stage", stage], check=False, env=env, text=True, capture_output=True)
    assert second.returncode != 0
    assert "staging directory must be empty" in second.stderr
    assert marker.read_text() == "preserve me"
    assert lane_json.read_text() == '{"marker": "preserve"}'
    assert not (stage / "home/home").exists()


@pytest.mark.parametrize("name", [".hidden", "..hidden", "broken-link"])
def test_stage_rejects_hidden_files_and_broken_links(tmp_path, name):
    """Every kind of existing directory entry prevents staging."""
    stage = tmp_path / "stage"
    stage.mkdir()
    entry = stage / name
    if name == "broken-link":
        entry.symlink_to("missing")
    else:
        entry.write_text("keep")
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path)}
    result = subprocess.run([HERE / "build", "stage", stage], check=False, env=env, text=True, capture_output=True)
    assert result.returncode == 2
    assert "staging directory must be empty" in result.stderr
    assert list(stage.iterdir()) == [entry]


def test_sandbox_is_the_final_image_stage():
    """A plain Docker build selects sandbox rather than the check stage."""
    stages = [line for line in (HERE / "lane.dockerfile").read_text().splitlines() if line.startswith("FROM ")]
    assert stages[-1] == "FROM lane AS sandbox"


@pytest.mark.parametrize(
    "prompt,launcher_exit,team_exit",
    [("", 0, 0), ("-", 0, 0), ("--help", 0, 0), ('do this; $(touch unexpected)\nnext line', 0, 0),
     ("prompt", 9, 0), ("prompt", 0, 3), ("prompt", 0, 4), ("prompt", 0, 1), ("prompt", 0, 2), ("prompt", 0, 17)],
)
def test_service_start_delivers_prompt_once_and_keeps_service_environment(tmp_path, prompt, launcher_exit, team_exit):
    """A service launch preserves its environment and attempts a nonempty prompt."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text("{}")
    (home / ".lane-env").write_text("")
    (home / ".lane-keys").write_text("APP_KEY api.example.test\nNOT_SET api.example.test\n")
    (home / ".lane-env").chmod(0o644)
    root = tmp_path / "opt/lane"
    (root / "plugin/launch").mkdir(parents=True)
    (root / "plugin/bin").mkdir()
    (root / "plugin/server").mkdir()
    (root / "plugin/templates/team-run").mkdir(parents=True)
    roster = tmp_path / "roster.json"
    roster.write_text('{"rungs": {}}')
    (root / "lane.json").write_text('{"roster": "' + str(roster) + '", "rungs": {}}')
    (root / "lane.env").write_text('export LANE_SETUP="service setup"\n')
    (root / "plugin/templates/team-run/team.toml").write_text('setup_check = ""\n')
    run = tmp_path / "runs/this-run"
    run.mkdir(parents=True)
    launcher = root / "plugin/launch/mac"
    launcher.write_text(
        '#!/bin/bash\nif [[ ${SE_PROMPT+x} || ${launch_prompt+x} ]]; then touch "$HOME/inherited"; fi\n'
        f'printf "%s\\n" "{run}" "session: fake"\nexit {launcher_exit}\n'
    )
    launcher.chmod(0o755)
    team = root / "plugin/bin/team"
    team.write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" >> "$HOME/team-args"\ncat > "$HOME/prompt"\necho "delivery {team_exit}"\nexit {team_exit}\n')
    team.chmod(0o755)
    setup_db = root / "plugin/server/setup-db"
    setup_db.write_text("#!/bin/bash\nexit 0\n")
    setup_db.chmod(0o755)
    commands = tmp_path / "bin"
    commands.mkdir()
    for name, body in {
        "lane-commits": "exit 0",
        "lane-plugin": "exit 0",
        "lane-roster": f'printf "%s\\n" "{roster}"',
        "lane-usage": "exit 0",
        "lane-mcp": "exit 0",
        "curl": "exit 22",
        "rex": "exit 0",
        "lane-repo": '[[ -e $HOME/gh-ready ]] || exit 23; umask > "$HOME/repo-umask"; printf "%s\\n" "$HOME/workspace/project"',
        "gh": 'if [[ $* == "auth setup-git" ]]; then touch "$HOME/gh-ready"; else cat >/dev/null; fi',
    }.items():
        path = commands / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    workspace = tmp_path / "workspace"
    (workspace / "project/.git").mkdir(parents=True)
    persistent = tmp_path / "persistent.sh"
    persistent.touch()
    marker = tmp_path / "lane-usage.run"
    script = (HERE / "bin/lane-start").read_text()
    script = script.replace("/opt/lane", str(root))
    script = re.sub(r"(?<![\w}])/workspace/", str(workspace) + "/", script)
    script = script.replace("/etc/sandbox-persistent.sh", str(persistent)).replace("/dev/shm/lane-usage.run", str(marker))
    env = {
        "HOME": str(home), "PATH": f"{commands}:{os.environ['PATH']}", "SE_NAME": "lane-a",
        "SE_REPO": "org/project", "SE_PROMPT": prompt, "ANTHROPIC_BASE_URL": "http://proxy.test",
        "SE_BRANCH": "work/topic", "SE_WORKFLOW_ID": "trace", "SE_UNRELATED": "extra",
        "SE_WORKFLOW_URL": "http://relay.test/trace", "SE_WORKFLOW_KEY": "stand-in",
        "SE_WORKFLOW_RUN": "sandbox-1", "SE_WORKFLOW_SEAT": "sandbox", "APP_KEY": "made-up",
        "ANTHROPIC_AUTH_TOKEN": "proxy-token", "MCP_GATEWAY_URL": "http://mcp.test", "GH_REPO": "org/project",
        "SSL_CERT_FILE": "/test/ca.pem",
        "GH_TOKEN": "synthetic-token",
    }
    result = subprocess.run(["bash", "-c", 'umask 022; exec bash -s -- "$@"', "bash", "lane-a"], check=False,
                            input=script, cwd=tmp_path, env=env, text=True, capture_output=True)
    expected = launcher_exit or (team_exit if prompt and team_exit not in (3, 4) else 0)
    assert result.returncode == expected, result.stderr
    assert (home / "repo-umask").read_text().strip() == "0022"
    assert (home / ".lane-env").stat().st_mode & 0o777 == 0o600
    assert (home / "workspace/project").is_symlink()
    assert result.stdout.splitlines() == [str(run), "session: fake"]
    if prompt and not launcher_exit:
        assert (home / "team-args").read_text().splitlines() == ["--run", str(run), "send", "orchestrator", "-", "--from", "launcher"]
        assert (home / "prompt").read_text() == prompt
        assert f"delivery {team_exit}" in result.stderr
    else:
        assert not (home / "team-args").exists()
    assert not (tmp_path / "unexpected").exists()
    saved = (home / ".lane-env").read_text()
    assert "LANE_PROXY=" in saved and "LANE_PROXY_KEY=" in saved
    assert "MCP_GATEWAY_URL=" in saved and "SSL_CERT_FILE=" in saved and "SE_NAME=" in saved
    assert "export APP_KEY=made-up\n" in saved and "NOT_SET" not in saved
    service = {line for line in saved.splitlines() if line.startswith("export SE_")}
    assert service == {
        "export SE_NAME=lane-a", "export SE_REPO=org/project", "export SE_BRANCH=work/topic", "export SE_WORKFLOW_ID=trace",
        "export SE_WORKFLOW_LANE=lane-a",
        "export SE_WORKFLOW_URL=http://relay.test/trace", "export SE_WORKFLOW_KEY=stand-in",
    }
    assert not (home / "inherited").exists()


@pytest.mark.parametrize("mounted", [False, True])
@pytest.mark.parametrize("branch,other", [("", False), ("work/topic", False), ("work/topic", True),
                                          ("missing", False), ("tag-only", False)])
def test_service_resolves_project_before_setup(tmp_path, mounted, branch, other):
    """Resolve the project without moving local changes onto another branch."""
    home = tmp_path / "home"
    home.mkdir()
    commands = tmp_path / "bin"
    commands.mkdir()
    shutil.copy(HERE / "bin/lane-repo", commands)
    for name, body in {"gh": "echo org/project", "lane-ready": 'git branch --show-current > "$HOME/prepared"'}.items():
        command = commands / name
        command.write_text(f"#!/bin/bash\n{body}\n")
        command.chmod(0o755)
    source = tmp_path / "org/project.git"
    (home / ".gitconfig").write_text(
        f'[user]\n name = Test\n email = test@example.com\n[url "{source.as_uri()}"]\n insteadOf = https://github.com/org/project.git\n'
    )
    env = {"HOME": str(home), "PATH": f"{commands}:{os.environ['PATH']}", "GIT_CONFIG_NOSYSTEM": "1",
           "SE_NAME": "lane-a", "SE_REPO": "org/project"}
    if branch:
        env["SE_BRANCH"] = branch
    subprocess.run(["git", "init", "-q", "-b", "main", source], env=env, check=True)
    (source / "tracked").write_text("base\n")
    subprocess.run(["git", "-C", source, "add", "tracked"], env=env, check=True)
    subprocess.run(["git", "-C", source, "commit", "-qm", "initial"], env=env, check=True)
    subprocess.run(["git", "-C", source, "branch", "work/topic"], env=env, check=True)
    subprocess.run(["git", "-C", source, "tag", "tag-only"], env=env, check=True)
    workspace = tmp_path / "workspace"
    project = workspace / "project"
    project.mkdir(parents=True)
    if mounted:
        subprocess.run(["git", "clone", "-q", source.as_uri(), project], env=env, check=True)
        (project / "tracked").write_text("staged\n")
        subprocess.run(["git", "add", "tracked"], cwd=project, env=env, check=True)
        (project / "tracked").write_text("unstaged\n")
        (project / "local").write_text("untracked\n")
    script = (HERE / "bin/lane-start").read_text().split("# Where the work starts")[0]
    script = re.sub(r"(?<![\w}])/workspace/", str(workspace) + "/", script.replace("/opt/lane", str(tmp_path)))

    def start():
        """Run the service checkout portion of lane-start with a disposable workspace."""
        return subprocess.run(["bash", "-s", "--", "lane-a"], check=False, input=script + 'echo "$dir"\n', cwd=project,
                              env=env, text=True, capture_output=True)

    result = start()
    if branch in {"missing", "tag-only"}:
        assert result.returncode != 0
        assert branch in result.stderr
        assert not (home / "prepared").exists()
        return
    assert result.returncode == 0, result.stderr
    checkout = home / "workspace/project"
    selected = Path(result.stdout.strip())
    assert (home / "prepared").read_text().strip() == (branch or "main")
    if mounted and branch:
        assert selected.parent == project / ".worktrees"
    else:
        assert selected == (project if mounted else checkout).resolve()
    assert checkout.is_symlink() == mounted
    if branch:
        (home / "prepared").unlink()
        if other:
            mirror = tmp_path / "mirror.git"
            subprocess.run(["git", "clone", "-q", "--bare", source, mirror], env=env, check=True)
            subprocess.run(["git", "-C", selected, "remote", "add", "-f", "other", mirror], env=env, check=True)
            subprocess.run(["git", "-C", selected, "branch", "-u", f"other/{branch}"], env=env, check=True)
        subprocess.run(["git", "-C", source, "switch", "-q", branch], env=env, check=True)
        (source / "tracked").write_text("advanced\n")
        subprocess.run(["git", "-C", source, "commit", "-qam", "advance"], env=env, check=True)
        if mounted:
            moved = project / ".worktrees/other name"
            subprocess.run(["git", "-C", project, "worktree", "move", selected, moved], env=env, check=True)
            selected = moved
        elif not other:
            subprocess.run(["git", "-C", selected, "branch", "--unset-upstream"], env=env, check=True)
        again = start()
        assert again.returncode == 0, again.stderr
        assert again.stdout.strip() == str(selected)
        assert (home / "prepared").read_text().strip() == branch
        assert (selected / "tracked").read_text() == "advanced\n"
    if mounted:
        assert subprocess.check_output(["git", "branch", "--show-current"], cwd=project, env=env).strip() == b"main"
        assert subprocess.check_output(["git", "show", ":tracked"], cwd=project, env=env) == b"staged\n"
        assert (project / "tracked").read_text() == "unstaged\n"
        assert (project / "local").read_text() == "untracked\n"


@pytest.mark.parametrize("status,expected", [(0, 0), (3, 0), (4, 0), (1, 1), (2, 2), (17, 17)])
def test_warning_hook_forwards_actual_service_message(tmp_path, status, expected):
    """Forward the service warning once with the wrap-up steps, and distinguish sent notices from failures."""
    hook = HERE / "bin/se-on-warning"
    assert hook.is_file()
    root = tmp_path / "plugin/bin"
    root.mkdir(parents=True)
    team = root / "team"
    team.write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" >> "$HOME/team-args"\nexit {status}\n')
    team.chmod(0o755)
    run = tmp_path / "runs/current"
    run.mkdir(parents=True)
    marker = tmp_path / "usage.run"
    marker.write_text(str(run) + "\n")
    script = hook.read_text().replace("/opt/lane/plugin", str(root.parent)).replace("/dev/shm/lane-usage.run", str(marker))
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "SE_WARNING_MESSAGE": "Expires soon. It is stopped then and its files are kept.", "SE_ON_TIMEOUT": "stop"}
    result = subprocess.run(["bash", "-s"], check=False, input=script, env=env, text=True, capture_output=True)
    assert result.returncode == expected, result.stderr
    sent = (tmp_path / "team-args").read_text().splitlines()
    message = sent.pop(4)
    assert sent == ["--run", str(run), "send", "orchestrator", "--from", "minder", "--when-idle"]
    assert message.startswith(env["SE_WARNING_MESSAGE"] + " Wrap up now: ")
    assert message.endswith("write the handoff, then run lane-done.")


def test_diverged_branch_leaves_main_status_clean(tmp_path):
    """A failed fast-forward must not expose the linked worktree in the original clone."""
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
    (tmp_path / ".gitconfig").write_text('[user]\n name = Test\n email = test@example.com\n')
    source = tmp_path / "source/project"
    clone = tmp_path / "workspace/project"

    def git(folder, *args):
        """Run Git in the isolated checkout and return its standard output."""
        return subprocess.check_output(["git", *args], cwd=folder, env=env)

    git(tmp_path, "init", "-q", "-b", "main", source)
    git(source, "commit", "-qm", "base", "--allow-empty")
    git(tmp_path, "clone", "-q", source.as_uri(), clone)
    for repo, message in [(source, "remote"), (clone, "local")]:
        git(repo, "switch", "-qc", "topic")
        git(repo, "commit", "-qm", message, "--allow-empty")
    git(clone, "switch", "-q", "main")
    result = subprocess.run([HERE / "bin/lane-repo", source.as_uri(), "topic"], env=env, capture_output=True, check=False)
    assert result.returncode != 0
    assert b"fast-forward" in result.stderr
    assert git(clone, "status", "--porcelain") == b""
    assert git(clone, "branch", "--show-current") == b"main\n"
    assert git(clone, "log", "-1", "--format=%s", "topic") == b"local\n"


def test_existing_clone_gets_save_excludes(tmp_path):
    """An existing clone pulls its upstream and ignores the save archive and lane worktrees."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text('[user]\n name = Test\n email = test@example.com\n')
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
    source = tmp_path / "source/project"
    source.parent.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", source], env=env, check=True)
    subprocess.run(["git", "-C", source, "commit", "-q", "--allow-empty", "-m", "initial"], env=env, check=True)
    clone = home / "workspace/project"
    clone.parent.mkdir()
    subprocess.run(["git", "clone", "-q", f"file://{source}", clone], env=env, check=True)
    (source / "update").write_text("from origin")
    subprocess.run(["git", "add", "update"], cwd=source, env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "advance main"], cwd=source, env=env, check=True)
    commands = tmp_path / "commands"
    commands.mkdir()
    script = commands / "lane-repo"
    shutil.copy(HERE / "bin/lane-repo", script)
    ready = commands / "lane-ready"
    ready.write_text('#!/bin/bash\ncat update >> "$HOME/prepared"\n')
    ready.chmod(0o755)
    for _ in range(2):
        result = subprocess.run([script, f"file://{source}"], check=False, env=env, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
    assert (home / "prepared").read_text() == "from origin" * 2
    exclude = (clone / ".git/info/exclude").read_text().splitlines()
    for item in ("/.worktrees/", "/.claude/worktrees/", "/.lane-save.tgz"):
        assert exclude.count(item) == 1


def test_service_done_requests_finish_after_board_and_record(tmp_path):
    """A successful lane-done asks the service to finish after recording the end."""
    (tmp_path / ".lane.json").write_text('{"lineup":"example","store":"postgresql:///rex_agent_team?port=5433"}')
    plugin = tmp_path / "plugin/bin"
    plugin.mkdir(parents=True)
    board = plugin / "board"
    board.write_text('#!/bin/bash\necho board >> "$HOME/order"\n')
    board.chmod(0o755)
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in ("psql", "lane-commits"):
        path = commands / name
        path.write_text(f'#!/bin/bash\necho {name} >> "$HOME/order"\n')
        path.chmod(0o755)
    done = tmp_path / "se-done"
    done.write_text('#!/bin/bash\necho se-done >> "$HOME/order"\n')
    done.chmod(0o755)
    script = (HERE / "bin/lane-done").read_text().replace("/opt/se/se-done", str(done))
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}", "TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(plugin.parent), "SE_NAME": "example"}
    result = subprocess.run(["bash", "-s"], check=False, input=script, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "order").read_text().splitlines() == ["board", "lane-commits", "psql", "se-done"]
    assert "service" in result.stdout.lower()


def test_service_done_sends_board_outcomes(tmp_path):
    """A traced lane sends its board's graded events before the service ends it."""
    (tmp_path / ".lane.json").write_text('{"lineup":"example","store":"postgresql:///rex_agent_team?port=5433"}')
    run = tmp_path / "run"
    run.mkdir()
    events = [
        {"id": "T1", "op": "outcome", "for_seat": "agent1", "rounds": 2},
        {"id": "T1", "op": "finding", "for_seat": "agent1"},
        {"id": "T2", "op": "round", "by": "orchestrator", "for_seat": "agent2"},
    ]
    (run / "tickets.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (run / "agents.json").write_text(json.dumps({"agents": {
        "agent1": {"model": "model-a"}, "agent2": {"model": "model-b"},
    }}))
    plugin = tmp_path / "plugin"
    (plugin / "bin").mkdir(parents=True)
    (plugin / "scripts").symlink_to(HERE.parent / "scripts", target_is_directory=True)
    commands = tmp_path / "bin"
    commands.mkdir()
    done = tmp_path / "se-done"
    for path, body in {
        plugin / "bin/board": "exit 0", commands / "psql": "exit 0",
        commands / "lane-commits": "exit 0", commands / "timeout": 'shift; exec "$@"',
        commands / "se": 'printf "%s\\n" "$@" > "$HOME/se-args"', done: "exit 0",
    }.items():
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    script = (HERE / "bin/lane-done").read_text().replace("/opt/se/se-done", str(done))
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}",
           "TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(plugin), "TEAM_RUN": str(run),
           "SE_WORKFLOW_ID": "trace"}
    result = subprocess.run(["bash", "-s"], check=False, input=script, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    args = (tmp_path / "se-args").read_text().splitlines()
    assert args[:3] == ["workflow", "done", "--outcomes"]
    assert json.loads(args[3]) == {
        "counts": {"outcome": 1, "round": 1, "finding": 1, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
        "seats": [
            {"seat": "agent1", "models": ["model-a"], "pr_rounds": 2, "outcome": 1, "round": 0, "finding": 1, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
            {"seat": "agent2", "models": ["model-b"], "pr_rounds": 0, "outcome": 0, "round": 1, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
        ],
    }


@pytest.mark.parametrize(("failure", "calls", "unreadable"), [
    ("No such option: --outcomes", ["workflow done --outcomes", "workflow done"], False),
    ("No such option: \x1b[1m-\x1b[0m\x1b[1m-outcomes\x1b[0m", ["workflow done --outcomes", "workflow done"], False),
    ("service unavailable", ["workflow done --outcomes"], False),
    ("unused", ["workflow done"], True),
])
def test_service_done_retries_only_an_unknown_outcomes_option(tmp_path, failure, calls, unreadable):
    """An older CLI gets a plain end; another failure does not duplicate an end."""
    (tmp_path / ".lane.json").write_text('{"lineup":"example","store":"postgresql:///rex_agent_team?port=5433"}')
    run = tmp_path / "run"
    run.mkdir()
    if unreadable:
        (run / "tickets.jsonl").write_text("not json\n")
    plugin = tmp_path / "plugin"
    (plugin / "bin").mkdir(parents=True)
    (plugin / "scripts").symlink_to(HERE.parent / "scripts", target_is_directory=True)
    commands = tmp_path / "bin"
    commands.mkdir()
    done = tmp_path / "se-done"
    for path, body in {
        plugin / "bin/board": "exit 0", commands / "psql": "exit 0",
        commands / "lane-commits": "exit 0", commands / "timeout": 'shift; exec "$@"',
        commands / "se": f'echo "$1 $2 $3" >> "$HOME/calls"; if [[ $# == 4 ]]; then echo "{failure}" >&2; exit 2; fi',
        done: 'echo done >> "$HOME/calls"',
    }.items():
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    script = (HERE / "bin/lane-done").read_text().replace("/opt/se/se-done", str(done))
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}",
           "TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(plugin), "TEAM_RUN": str(run),
           "SE_WORKFLOW_ID": "trace"}
    result = subprocess.run(["bash", "-s"], check=False, input=script, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert [line.strip() for line in (tmp_path / "calls").read_text().splitlines()] == [*calls, "done"]
    assert ("workflow was not told" in result.stderr) == (failure == "service unavailable")
    assert ("board outcomes could not be read" in result.stderr) == unreadable


def test_service_done_finishes_when_outcomes_collector_stalls(tmp_path):
    """A stalled collector cannot prevent a plain end and service finish."""
    (tmp_path / ".lane.json").write_text('{"lineup":"example","store":"postgresql:///rex_agent_team?port=5433"}')
    plugin = tmp_path / "plugin"
    (plugin / "bin").mkdir(parents=True)
    (plugin / "scripts").mkdir()
    commands = tmp_path / "bin"
    commands.mkdir()
    done = tmp_path / "se-done"
    for path, body in {
        plugin / "bin/board": "exit 0", plugin / "scripts/with-python": "exec sleep 60",
        commands / "psql": "exit 0", commands / "lane-commits": "exit 0",
        # macOS has no timeout: this one ends the collector's short limit as GNU's does, with 124
        commands / "timeout": '[[ $1 != 0.1 ]] || exit 124\nshift\nexec "$@"',
        commands / "se": 'echo "$*" >> "$HOME/calls"', done: 'echo done >> "$HOME/calls"',
    }.items():
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    script = (HERE / "bin/lane-done").read_text().replace("/opt/se/se-done", str(done))
    script = script.replace('timeout 30 "${LANE_PLUGIN', 'timeout 0.1 "${LANE_PLUGIN')
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}",
           "TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(plugin), "TEAM_RUN": str(tmp_path / "run"),
           "SE_WORKFLOW_ID": "trace"}
    proc = subprocess.Popen(["bash", "-s"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, text=True, start_new_session=True)
    timed_out = False
    try:
        _, stderr = proc.communicate(input=script, timeout=30)  # a busy Mac takes 5 to start it all
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(proc.pid, signal.SIGTERM)
        _, stderr = proc.communicate(timeout=1)
    assert not timed_out, "the collector blocked lane completion"
    assert proc.returncode == 0, stderr
    assert (tmp_path / "calls").read_text().splitlines() == ["workflow done", "done"]
    assert "board outcomes could not be read" in stderr


@pytest.mark.parametrize(("traced", "se_exit"), [(True, 0), (True, 1), (False, 0)])
def test_service_done_tells_the_workflow_before_the_service_ends_the_lane(tmp_path, traced, se_exit):
    """The run's end reaches the workflow under the run's own name, and a refusal does not keep the lane up."""
    (tmp_path / ".lane.json").write_text('{"lineup":"example","store":"postgresql:///rex_agent_team?port=5433"}')
    plugin = tmp_path / "plugin/bin"
    commands = tmp_path / "bin"
    plugin.mkdir(parents=True)
    commands.mkdir()
    done = tmp_path / "se-done"
    for path, body in {
        plugin / "board": "exit 0", commands / "psql": "exit 0", commands / "lane-commits": "exit 0",
        commands / "timeout": 'shift; exec "$@"', done: 'echo se-done >> "$HOME/order"',
        commands / "se": f'echo "se $* run=$SE_WORKFLOW_RUN" >> "$HOME/order"; exit {se_exit}',
    }.items():
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    script = (HERE / "bin/lane-done").read_text().replace("/opt/se/se-done", str(done))
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}", "TEAM_SEAT": "orchestrator",
           "LANE_PLUGIN": str(plugin.parent), "TEAM_RUN": "/runs/2026-01-02-030405-example",
           "SE_WORKFLOW_RUN": "sandbox-1"} | ({"SE_WORKFLOW_ID": "trace"} if traced else {})
    result = subprocess.run(["bash", "-s"], check=False, input=script, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    told = ["se workflow done run=2026-01-02-030405-example"] if traced else []
    assert (tmp_path / "order").read_text().splitlines() == [*told, "se-done"]
    assert ("was not told" in result.stderr) == bool(se_exit)


@pytest.mark.parametrize("broken", ["", "pi"])
def test_service_start_adds_the_tracing_hooks_without_connecting(tmp_path, broken):
    """The service gives the workflow, so se's installer adds each CLI's hooks and nothing asks it to connect."""
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    plugin = tmp_path / ".local/share/live-traces/plugins/live-traces"
    plugin.mkdir(parents=True)
    (tmp_path / "plugins").mkdir()
    python = tmp_path / "tools/standardenvs/bin/python"
    python.parent.mkdir(parents=True)
    commands = tmp_path / "bin"
    commands.mkdir()
    for path, body in {
        commands / "uv": f'[[ $* == "tool dir" ]] && echo {tmp_path}/tools',
        commands / "se": f"touch {tmp_path}/se-called",
        python: f'grep -q "_INSTALLERS\\[sys.argv\\[1\\]\\]" && [[ $1 == -I ]] && echo "$3" >> {tmp_path}/added && [[ $3 != "{broken}" ]]',
        **{commands / cli: "exit 0" for cli in ("codex", "agy", "pi", "cursor-agent")},
    }.items():
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:/usr/bin:/bin", "lane": "billing", "SE_NAME": "billing",
           "SE_WORKFLOW_ID": "trace", "TEAM_PLUGINS_ROOT": str(tmp_path / "plugins")}
    run = subprocess.run(["bash", "-c", step + '\nprintf %s "$SE_WORKFLOW_LANE"'], check=False, env=env, text=True, capture_output=True)
    assert run.returncode == 0 and run.stdout == "billing", run.stderr
    assert (tmp_path / "added").read_text().split() == ["codex", "antigravity", "pi", "grok"]
    assert (tmp_path / "plugins/live-traces").is_dir() and not (tmp_path / "se-called").exists()
    assert (tmp_path / ".lane-env").read_text() == "export SE_WORKFLOW_LANE=billing\n"
    assert run.stderr == (f"lane-start: se could not add its hooks, so {broken} seats are not traced\n" if broken else "")


def test_service_save_archives_linked_clone_and_board_dump(tmp_path):
    """A service save keeps linked checkout changes and its board dump."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text('[user]\n name = Test\n email = test@example.com\n')
    (home / ".lane-env").write_text("")
    log = home / ".claude/projects/example/session.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text("trace")
    repo = tmp_path / "external/project"
    repo.parent.mkdir()
    commands = tmp_path / "bin"
    commands.mkdir()
    env = {"HOME": str(home), "PATH": f"{commands}:{os.environ['PATH']}", "SE_NAME": "example", "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", "-b", "main", repo], env=env, check=True)
    (repo / "tracked").write_text("before\n")
    subprocess.run(["git", "-C", repo, "add", "tracked"], env=env, check=True)
    subprocess.run(["git", "-C", repo, "commit", "-qm", "base"], env=env, check=True)
    (repo / "tracked").write_text("after\n")
    (home / "workspace").mkdir()
    (home / "workspace/project").symlink_to(repo, target_is_directory=True)
    for name, body in {"flock": "exit 0", "pg_isready": "exit 0", "psql": "cat >/dev/null; echo events\\|1", "pg_dump": "echo board-dump"}.items():
        path = commands / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    shm = tmp_path / "shm"
    shm.mkdir()
    script = (HERE / "sync/pack.sh").read_text().replace("/dev/shm", str(shm))
    script = script[:script.index("seat_of()")] + script[script.index("export GIT_OPTIONAL_LOCKS"):]
    result = subprocess.run(["bash", "-s"], check=False, input=script.encode(), env=env, capture_output=True)
    assert result.returncode == 0, result.stderr
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        assert b"+after" in archive.extractfile("lane-saved/unpushed/project/workspace/project.patch").read()
        assert archive.extractfile("lane-saved/board.sql").read() == b"board-dump\n"


@pytest.mark.parametrize("failure,service", [("dump", True), ("repo", True), ("repo", False)])
def test_incomplete_service_save_fails_after_writing_archive(tmp_path, failure, service):
    """The service can retry incomplete saves; the existing Mac save still returns success."""
    (tmp_path / ".lane-env").write_text("")
    trace = tmp_path / ".claude/projects/example/session.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text("trace")
    if failure == "repo":
        (tmp_path / "workspace/broken/.git").mkdir(parents=True)
    commands = tmp_path / "bin"
    commands.mkdir()
    for name, body in {
        "flock": "exit 0", "pg_isready": "exit 0", "psql": "cat >/dev/null; echo events\\|1",
        "pg_dump": "exit 1" if failure == "dump" else "echo board-dump",
    }.items():
        command = commands / name
        command.write_text(f"#!/bin/bash\n{body}\n")
        command.chmod(0o755)
    shm = tmp_path / "shm"
    shm.mkdir()
    script = (HERE / "sync/pack.sh").read_text().replace("/dev/shm", str(shm))
    script = script[:script.index("seat_of()")] + script[script.index("export GIT_OPTIONAL_LOCKS"):]
    env = {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}"}
    if service:
        env["SE_NAME"] = "example"
    result = subprocess.run(["bash", "-s"], check=False, input=single_list_pack(script).encode(), env=env, capture_output=True)
    assert result.returncode == (1 if service else 0), result.stderr
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        assert archive.extractfile(".claude/projects/example/session.jsonl").read() == b"trace"
        assert archive.extractfile("lane-saved/not-saved").read()


def archive_fixture(tmp_path, **overrides):
    """Prepare a save with isolated home, fake service commands and no seat shutdown."""
    (tmp_path / ".lane-env").write_text("")
    trace = tmp_path / ".claude/projects/example/session.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text("trace")
    commands = tmp_path / "bin"
    commands.mkdir()
    fake = {"flock": "exit 0", "pg_isready": "exit 0", "psql": "cat >/dev/null; echo events\\|1", "pg_dump": "echo board-dump"}
    for name, body in (fake | overrides).items():
        command = commands / name
        command.write_text(f"#!/bin/bash\n{body}\n")
        command.chmod(0o755)
    shm = tmp_path / "shm"
    shm.mkdir()
    script = (HERE / "sync/pack.sh").read_text().replace("/dev/shm", str(shm))
    script = script[:script.index("seat_of()")] + script[script.index("export GIT_OPTIONAL_LOCKS"):]
    return script, {"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}"}


@pytest.mark.parametrize("service,tar_status", [(True, 0), (True, 1), (True, 2), (False, 1), (False, 2)])
def test_service_propagates_archive_failure_and_mac_keeps_existing_behavior(tmp_path, service, tar_status):
    """Service returns tar errors; Mac retains its tolerated tar statuses."""
    script, env = archive_fixture(tmp_path, tar=f'printf "archive"; exit {tar_status}')
    if service:
        env["SE_NAME"] = "example"
    result = subprocess.run(["bash", "-s"], check=False, input=script.encode(), env=env, capture_output=True)
    assert result.stdout == b"archive"
    assert result.returncode == (tar_status if service else 0)


@pytest.mark.parametrize("service", [True, False])
def test_service_rejects_incomplete_file_listing_after_archive(tmp_path, service):
    """A failed trace listing makes a service save fail, while Mac keeps its archive."""
    find = shutil.which("find")
    script, env = archive_fixture(tmp_path, find=f'''"{find}" "$@"; code=$?; [[ $* != *antigravity-oauth-token* ]] || exit 1; exit "$code"''')
    if service:
        env["SE_NAME"] = "example"
    result = subprocess.run(["bash", "-s"], check=False, input=script.encode(), env=env, capture_output=True)
    assert result.returncode == (1 if service else 0), result.stderr
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        assert b"a folder that could not be listed" in archive.extractfile("lane-saved/files.sha256").read()
