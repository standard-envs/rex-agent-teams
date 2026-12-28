"""The launchers: launch/lanes finds issue-lanes beside agent-team in a checkout and in a plugin
install, alert-triage goes through it, and the Mac layout needs an ssh destination."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def env_without(*names: str) -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in names}


def python(path: Path, version: str) -> Path:
    """A python3 that says it is `version`: too old answers the check with exit 1."""
    path.parent.mkdir(exist_ok=True)
    old = "exit 1" if version < "3.14" else "exit 0"
    path.write_text(f'#!/bin/sh\n[ "$1" = -c ] && {old}\necho "$0" "$@"\n')
    path.chmod(0o755)
    return path


def test_board_and_team_skip_a_python_that_is_too_old(tmp_path):
    python(tmp_path / "old" / "python3", "3.09")
    new = python(tmp_path / "new" / "python3.14", "3.14")
    path = f"{tmp_path / 'old'}:{tmp_path / 'new'}:/usr/bin:/bin"
    for name in ("board", "team"):
        link = tmp_path / name
        link.symlink_to(PLUGIN / "bin" / name)  # found from a link too
        got = subprocess.run(
            [str(link), "show", "two words"],
            capture_output=True,
            text=True,
            env={**env_without("AGENT_TEAM_PYTHON"), "PATH": path},
        )
        assert got.stdout == f"{new} {PLUGIN / 'scripts' / name}.py show two words\n"


def test_lanes_runs_issue_lanes_from_a_checkout():
    got = subprocess.run(
        ["bash", str(PLUGIN / "launch" / "lanes"), "--help"],
        capture_output=True,
        text=True,
        env=env_without("ISSUE_LANES_DIR"),
    )
    assert got.returncode == 0 and "lanes_up.py" in got.stdout


def test_lanes_and_alert_triage_find_issue_lanes_in_a_plugin_install(tmp_path):
    # Claude Code installs each plugin at <cache>/<marketplace>/<plugin>/<version>.
    mkt = tmp_path / "cache" / "rex-agent-teams"
    at = mkt / "rex-agent-team" / "0.8.0"
    (at / "launch").mkdir(parents=True)
    for name in ("lanes", "alert-triage"):
        shutil.copy(PLUGIN / "launch" / name, at / "launch" / name)
    fake = mkt / "rex-issue-lanes" / "0.3.0" / "scripts"
    fake.mkdir(parents=True)
    (fake / "lanes_up.py").write_text("import sys\nprint(*sys.argv[1:])\n")
    run = lambda name: subprocess.run(  # noqa: E731
        ["bash", str(at / "launch" / name), "--dry-run"],
        capture_output=True,
        text=True,
        env=env_without("ISSUE_LANES_DIR"),
    )
    assert run("lanes").stdout == "--dry-run\n"
    lineup = at.resolve() / "lineups" / "alert-triage.json"
    assert run("alert-triage").stdout == f"--lineup {lineup} --dry-run\n"


def test_lanes_says_what_to_install_when_issue_lanes_is_missing(tmp_path):
    at = tmp_path / "cache" / "rex-agent-teams" / "rex-agent-team" / "0.8.0"
    (at / "launch").mkdir(parents=True)
    shutil.copy(PLUGIN / "launch" / "lanes", at / "launch" / "lanes")
    got = subprocess.run(
        ["bash", str(at / "launch" / "lanes")],
        capture_output=True,
        text=True,
        env=env_without("ISSUE_LANES_DIR"),
    )
    assert got.returncode == 1 and "install the rex-issue-lanes plugin" in got.stderr


def test_the_server_launcher_refuses_an_option_it_does_not_know():
    # the Mac layout script that took an ssh destination is gone: Rex shows the session itself
    got = subprocess.run(
        ["bash", str(PLUGIN / "launch" / "server"), "--no-such-option"],
        capture_output=True,
        text=True,
    )
    assert got.returncode == 2 and "Unknown option: --no-such-option" in got.stderr
