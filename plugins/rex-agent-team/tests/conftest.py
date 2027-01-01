"""Shared fixtures. No test starts a database or reaches the team's real one."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(autouse=True)
def no_real_postgres(monkeypatch):
    """A DSN without its own host (`postgresql:///rex_agent_team`) reaches no real server from a test."""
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

    monkeypatch.setattr(board, "pr_needs", lambda t, cwd, **_: None)
    monkeypatch.setattr(board, "current_name", lambda repo: repo)  # no repo was renamed
    monkeypatch.setattr(board, "tell_orchestrator", lambda run, seat, text: None)


@pytest.fixture
def fake_pg(tmp_path, monkeypatch):
    """`fake_pg("name")` makes a run of one team whose record is this stand-in for Postgres, and gives its folder.
    It holds what board.py and slack.py ask of a team's record, for tests in this process."""
    sys.path.insert(0, str(SCRIPTS))
    import store

    runs, events, said, rated, real = {}, [], [], {}, store.store_for

    class Record(store.FileStore):
        pg, writes_views = True, False

        def __init__(self, run, team):
            super().__init__(run)
            self.run_id, self.team, self.roster = run.name, team, None

        def lock_path(self):
            return tmp_path / "team.lock"

        def event_lines(self, ticket=None):
            return [json.dumps({**e, "run_id": r}) for r, e in events if ticket in (None, e["id"])]

        def append_events(self, new):
            events.extend((self.run_id, e) for e in json.loads(json.dumps(new)))

        def roster_data(self):
            return json.loads(json.dumps(self.roster))

        def write_roster(self, data):
            self.roster = json.loads(json.dumps(data))

        def append_comment(self, ticket, by, body):
            ts = datetime.now(UTC).isoformat()
            said.append({"n": len(said) + 1, "ts": ts, "by": by, "ticket": ticket, "body": body, "run_id": self.run_id})

        def comments(self, ticket=None):
            return [c for c in said if ticket in (None, c["ticket"])]

        def rate(self, given, by):
            at = datetime.now(UTC).isoformat()
            rated[tuple(given[k] for k in ("lane", "run", "ticket", "attempt"))] = {"value": given, "ts": at}

        def ratings(self):
            return list(rated.values())

        def has_run_comment(self):
            return any(c["run_id"] == self.run_id for c in said)

    def new(name, roster, team="mac"):
        run = tmp_path / name
        run.mkdir()
        runs[run.resolve()] = record = Record(run, team)
        record.write_roster(roster)
        return run

    monkeypatch.setattr(store, "store_for", lambda run: runs.get(Path(run).resolve()) or real(run))
    return new


@pytest.fixture(autouse=True)
def no_named_person(monkeypatch):
    """The person is `user` in every test unless the test names them (human.py)."""
    monkeypatch.delenv("AGENT_TEAM_HUMAN", raising=False)
