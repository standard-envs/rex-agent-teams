"""tracker.py: the work comes from GitHub issues or Linear, chosen by the call's words, else a setting."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

scripts = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(scripts))
import tracker


@pytest.mark.parametrize(
    "words, want",
    [
        ("https://linear.app/acme/project/landing-page-1af161928581/overview",
         ("linear", "project", "https://linear.app/acme/project/landing-page-1af161928581/overview")),
        ("work this https://linear.app/acme/issue/ENG-42/fix-login please",
         ("linear", "issue", "https://linear.app/acme/issue/ENG-42/fix-login")),
        ("https://linear.app/acme/view/my-bugs-9f1", ("linear", "view", "https://linear.app/acme/view/my-bugs-9f1")),
        ("https://linear.app/acme/team/ENG/active", ("linear", "team", "https://linear.app/acme/team/ENG/active")),
        ("https://linear.app/acme/projects/all", ("linear", "list", "https://linear.app/acme/projects/all")),
        ("ENG-42", ("linear", "issue", "ENG-42")),
        ("linear: the landing page project", ("linear", "words", "the landing page project")),
        ("https://github.com/o/r/issues/12", ("github", "issue", "https://github.com/o/r/issues/12")),
        ("https://github.com/o/r/issues", ("github", "list", "https://github.com/o/r/issues")),
        ("https://github.com/o/r/issues/12#issuecomment-123",
         ("github", "issue", "https://github.com/o/r/issues/12#issuecomment-123")),
        ("https://github.com/o/r/issues?q=is%3Aopen+label%3Abug",
         ("github", "list", "https://github.com/o/r/issues?q=is%3Aopen+label%3Abug")),
        ("o/r#12", ("github", "issue", "o/r#12")),
        ("#12", ("github", "issue", "#12")),
        ("12", ("github", "issue", "12")),
        ("github: work the bugs label", ("github", "words", "work the bugs label")),
    ],
)
def test_the_words_name_the_tracker(monkeypatch, words, want):
    monkeypatch.setenv("AGENT_TEAM_TRACKER", "github" if want[0] == "linear" else "linear")
    assert tracker.resolve(words) == want


@pytest.mark.parametrize("setting, want", [(None, "github"), ("", "github"), ("Linear", "linear"),
                                           (" github ", "github")])
def test_without_a_link_the_setting_decides(monkeypatch, setting, want):
    if setting is None:
        monkeypatch.delenv("AGENT_TEAM_TRACKER", raising=False)
    else:
        monkeypatch.setenv("AGENT_TEAM_TRACKER", setting)
    assert tracker.resolve("pick up where we left off") == (want, "words", "pick up where we left off")
    assert tracker.resolve("") == (want, "none", "")


def test_an_unknown_setting_is_an_error(monkeypatch):
    monkeypatch.setenv("AGENT_TEAM_TRACKER", "jira")
    with pytest.raises(tracker.TrackerError, match="AGENT_TEAM_TRACKER"):
        tracker.resolve("anything")


def test_the_cli_prints_one_tab_separated_line(monkeypatch):
    env = {"PATH": "/usr/bin:/bin", "AGENT_TEAM_TRACKER": "linear"}
    got = subprocess.run([sys.executable, str(scripts / "tracker.py"), "meet", "your", "team"],
                         capture_output=True, text=True, env=env)
    assert (got.returncode, got.stdout) == (0, "linear\twords\tmeet your team\n")
    env["AGENT_TEAM_TRACKER"] = "jira"
    got = subprocess.run([sys.executable, str(scripts / "tracker.py")], capture_output=True,
                         text=True, env=env)
    assert got.returncode == 2 and "AGENT_TEAM_TRACKER" in got.stderr
