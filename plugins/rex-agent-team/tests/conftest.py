"""Shared fixtures: a throwaway Postgres cluster for the Postgres store's tests.

The cluster is made with initdb in a temp folder, listens on a unix socket only, and is removed
after the session. Tests that need it skip when no Postgres server binaries are installed (they
never touch the team's real database)."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def pg_bin() -> Path | None:
    found = shutil.which("initdb")
    if found:
        return Path(found).resolve().parent  # a cloud lane links initdb into a folder that has no psql
    for d in sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True):
        if (d / "initdb").exists():
            return d
    return None


@pytest.fixture(autouse=True)
def no_real_postgres(monkeypatch):
    """A DSN without its own host (`postgresql:///rex_agent_team`) reaches no real server from a test.
    The throwaway cluster's DSNs name their host and port, so they are unaffected."""
    monkeypatch.setenv("PGHOST", "/nonexistent-agent-team-tests")
    monkeypatch.setenv("PGPORT", "1")


@pytest.fixture(autouse=True)
def no_apps_cmux(monkeypatch):
    """The suite runs inside cmux, which sets CMUX_BUNDLED_CLI_PATH for every surface: a test's
    own fake `cmux` must be the one that runs, so a test that wants the variable sets it."""
    monkeypatch.delenv("CMUX_BUNDLED_CLI_PATH", raising=False)


@pytest.fixture(autouse=True)
def no_inherited_team_cli():
    """Each test chooses its own CLI, independent of the seat running the suite."""
    with pytest.MonkeyPatch.context() as env:
        env.delenv("TEAM_CLI", raising=False)
        yield


@pytest.fixture(autouse=True)
def no_inherited_lane_env(monkeypatch):
    """A cloud lane sets SE_WORKFLOW_LANE and TEAM_PLUGINS_ROOT for its seats: a test that wants
    either sets it explicitly."""
    monkeypatch.delenv("SE_WORKFLOW_LANE", raising=False)
    monkeypatch.delenv("TEAM_PLUGINS_ROOT", raising=False)
    for name in ("TEAM_SLACK_TOKEN", "TEAM_SLACK_USER"):  # a lane with Slack has both in every shell
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def no_real_github(monkeypatch):
    """`board take` asks GitHub about a seat's open PRs; in a test each one is clean unless the test
    says otherwise. Nor does a held seat message a real orchestrator."""
    sys.path.insert(0, str(SCRIPTS))
    import board

    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: None)
    monkeypatch.setattr(board, "current_name", lambda repo: repo)  # no repo was renamed
    monkeypatch.setattr(board, "tell_orchestrator", lambda run, seat, text: None)


@pytest.fixture(scope="session")
def pg_cluster():
    bindir = pg_bin()
    if bindir is None:
        pytest.skip("no Postgres server binaries (initdb) on this machine")
    root = Path(tempfile.mkdtemp(prefix="atpg"))
    data, sock = root / "data", root / "s"
    sock.mkdir()
    port = "5499"
    subprocess.run(
        [str(bindir / "initdb"), "-D", str(data), "-A", "trust", "-U", "test", "--no-sync"],
        check=True, capture_output=True,
    )
    opts = f"-k {sock} -p {port} -c listen_addresses='' -c fsync=off"
    subprocess.run(
        [str(bindir / "pg_ctl"), "-D", str(data), "-o", opts, "-l", str(root / "log"), "-w", "start"],
        check=True, capture_output=True,
    )
    try:
        yield f"postgresql:///postgres?host={sock}&port={port}&user=test"
    finally:
        subprocess.run([str(bindir / "pg_ctl"), "-D", str(data), "-m", "immediate", "stop"],
                       capture_output=True)
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def pg_dsn(pg_cluster):
    """A fresh database in the throwaway cluster, with the plugin's schema applied."""
    import sys

    sys.path.insert(0, str(SCRIPTS))
    import pg

    name = "t" + uuid.uuid4().hex[:12]
    pg.psql(pg_cluster, f"create database {name};", {})
    dsn = pg_cluster.replace("/postgres?", f"/{name}?")
    pg.migrate(dsn)
    return dsn


@pytest.fixture(scope="session")
def pg_psql(pg_cluster) -> str:
    """The throwaway cluster's psql by its full path, for a test that narrows PATH (pass it to pg.py
    as $AGENT_TEAM_PSQL). Session scope: it is found before any test's PATH changes."""
    return shlex.quote(str(pg_bin() / "psql"))


@pytest.fixture(autouse=True)
def no_named_person(monkeypatch):
    """The person is `user` in every test unless the test names them (human.py)."""
    monkeypatch.delenv("AGENT_TEAM_HUMAN", raising=False)
