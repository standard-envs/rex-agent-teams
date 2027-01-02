"""pg.py: how it calls psql, and that a failure is one line."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pg

def test_a_missing_psql_is_one_line(monkeypatch):
    monkeypatch.setenv("AGENT_TEAM_PSQL", "/nonexistent/psql")
    with pytest.raises(pg.PgError, match="cannot run /nonexistent/psql"):
        pg.rows("postgresql:///x", "select 1")


def test_a_bad_variable_name_is_refused():
    with pytest.raises(pg.PgError, match="bad variable name"):
        pg.rows("postgresql:///x", "select 1", **{"Bad-Name": "x"})


def test_the_command_line_limit_counts_bytes(tmp_path, monkeypatch):
    # Linux caps one argument at 128 KB of bytes; a CJK value is 3 bytes a character
    log = tmp_path / "argv.json"
    fake = tmp_path / "psql"
    fake.write_text(f"#!{sys.executable}\nimport json, sys\n"
                    f"open({str(log)!r}, 'w').write(json.dumps(sys.argv[1:]))\n")
    fake.chmod(0o755)
    monkeypatch.setenv("AGENT_TEAM_PSQL", str(fake))
    monkeypatch.setattr(pg, "BIG", 10)
    pg.run("postgresql:///unused", "select :'v';", v="漢" * 5)  # 5 characters, 15 bytes
    assert not any(a.startswith("--set=v=") for a in json.loads(log.read_text()))


def test_setup_with_no_server_says_how_to_start_one():
    with pytest.raises(pg.PgError, match="brew link --force postgresql@18 && brew services start postgresql@18"):
        pg.setup("postgresql:///rex_agent_team")  # the autouse guard points PGHOST nowhere


def test_a_call_waits_for_a_database_that_is_away_and_then_runs_once(tmp_path, monkeypatch, capsys):
    ran = tmp_path / "ran"
    fake = tmp_path / "psql"
    fake.write_text(f"#!/bin/bash\necho >> {ran}.tries; n=$(wc -l < {ran}.tries); ((n > 2)) || {{\n"
                    "why=('' 'timeout expired' 'FATAL:  the database system is starting up')\n"
                    """echo 'psql: error: connection to server at "mac" (100.64.0.1), port 5432 failed:' "${why[n]}" >&2; exit 2; }\n"""
                    f"cat >> {ran}\n")
    fake.chmod(0o755)
    monkeypatch.setenv("AGENT_TEAM_PSQL", str(fake))
    monkeypatch.setattr(pg, "AGAIN", 0)
    pg.run("postgresql://lanes@mac/lanes", "insert once;")
    assert ran.read_text() == "insert once;"
    assert capsys.readouterr().err == "waiting for the database on mac: timeout expired\n"


@pytest.mark.parametrize("why", ["FATAL:  password authentication failed", "server does not support SSL, but SSL was required"])
def test_a_login_the_server_refuses_is_not_waited_for(tmp_path, monkeypatch, why):
    fake = tmp_path / "psql"
    fake.write_text(f"""#!/bin/bash
cat >&2 <<'END'
psql: error: connection to server at "mac" (fd7a::1), port 5432 failed: Connection refused
connection to server at "mac" (100.64.0.1), port 5432 failed: {why}
END
exit 2
""")
    fake.chmod(0o755)
    monkeypatch.setenv("AGENT_TEAM_PSQL", str(fake))
    with pytest.raises(pg.PgError, match=why):
        pg.run("postgresql://lanes@mac/lanes", "select 1")
