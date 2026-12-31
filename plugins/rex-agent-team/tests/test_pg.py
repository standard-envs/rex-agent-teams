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
