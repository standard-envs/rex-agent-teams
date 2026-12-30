"""pg.py: values reach Postgres unchanged, failures are one line, the schema applies once, and
setup makes the database a lineup names."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pg

TABLES = {
    "schema_version", "runs", "seats", "events", "ledger", "messages", "logbook", "notes",
    "comments", "sessions", "grades", "master_grades",
}


def test_schema_applies_once(pg_dsn):
    assert pg.migrate(pg_dsn) == []  # pg_dsn already applied it
    assert pg.recorded(pg_dsn) == max(int(f.name[:3]) for f in pg.SCHEMA.glob("[0-9]*.sql"))
    got = pg.rows(pg_dsn, "select tablename from pg_tables where schemaname = 'public'")
    assert {r["tablename"] for r in got} == TABLES


@pytest.mark.parametrize(
    "value", ["it's", "a\nb", ":x $y :'v'", "'; drop table runs; --", "", "ünï ✓"]
)
def test_values_reach_postgres_unchanged(pg_dsn, value):
    assert pg.rows(pg_dsn, "select :'v' as v", v=value) == [{"v": value}]
    pg.run(pg_dsn, "insert into notes (team, key, value) values ('t', :'k', to_jsonb(:'k'::text))", k=value)
    assert pg.rows(pg_dsn, "select value from notes where key = :'k'", k=value) == [{"value": value}]


def test_a_failed_statement_is_one_line_naming_setup(pg_dsn):
    with pytest.raises(pg.PgError) as e:
        pg.rows(pg_dsn, "select * from no_such_table")
    msg = str(e.value)
    assert "no_such_table" in msg and "\n" not in msg and "launch/server --setup-db" in msg


def test_a_missing_psql_is_one_line(monkeypatch):
    monkeypatch.setenv("AGENT_TEAM_PSQL", "/nonexistent/psql")
    with pytest.raises(pg.PgError, match="cannot run /nonexistent/psql"):
        pg.rows("postgresql:///x", "select 1")


def test_a_bad_variable_name_is_refused():
    with pytest.raises(pg.PgError, match="bad variable name"):
        pg.rows("postgresql:///x", "select 1", **{"Bad-Name": "x"})


def test_a_large_value_reaches_postgres_unchanged(pg_dsn):
    # ~1.5 MB: past macOS ARG_MAX for the whole command line, and Linux's 128 KB per argument
    big = json.dumps([{"i": i, "text": "x" * 200 + "'\"`$\\"} for i in range(7000)]) + "\n"
    got = pg.rows(pg_dsn, "select :'v' = :'w' as same, length(:'v') as n", v=big, w=big)
    assert got == [{"same": True, "n": len(big)}]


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


def test_setup_creates_the_database_once_and_applies_the_schema(pg_cluster):
    dsn = pg_cluster.replace("/postgres?", "/agent_team_t?")
    first = pg.setup(dsn)
    assert "creating database agent_team_t" in first[0]
    assert pg.recorded(dsn) == max(int(f.name[:3]) for f in pg.SCHEMA.glob("[0-9]*.sql"))
    again = pg.setup(dsn)
    assert again == ["database agent_team_t: already there", "schema: already current"]


def test_setup_with_no_server_says_how_to_start_one():
    with pytest.raises(pg.PgError, match="brew link --force postgresql@18 && brew services start postgresql@18"):
        pg.setup("postgresql:///rex_agent_team")  # the autouse guard points PGHOST nowhere


def test_setup_reads_the_lineups_store(tmp_path, pg_cluster, capsys):
    bare = tmp_path / "bare.json"
    bare.write_text(json.dumps({"roster": "x.json"}))
    assert pg.main(["setup", "--lineup", str(bare)]) == 2
    assert f"pg: {bare} names no store" in capsys.readouterr().err
    dsn = pg_cluster.replace("/postgres?", "/agent_team_l?")
    named = tmp_path / "named.json"
    named.write_text(json.dumps({"store": dsn}))
    assert pg.main(["setup", "--lineup", str(named)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "creating database agent_team_l" and out[-1] == f"ready: {dsn}"


def test_comments_table_exists(pg_dsn):
    got = pg.rows(
        pg_dsn,
        "select column_name from information_schema.columns where table_name = 'comments' "
        "order by ordinal_position",
    )
    assert [r["column_name"] for r in got] == ["n", "team", "run_id", "ticket", "ts", "by", "body"]


def test_the_throwaway_cluster_takes_every_program_from_the_folder_initdb_links_to(tmp_path, monkeypatch, request):
    real, links = tmp_path / "18" / "bin", tmp_path / "links"
    real.mkdir(parents=True)
    links.mkdir()
    for name in ("initdb", "psql"):
        (real / name).write_text("#!/bin/sh\n")
        (real / name).chmod(0o755)
    (links / "initdb").symlink_to(real / "initdb")  # as the lane image does, with no link for psql
    monkeypatch.setenv("PATH", str(links))
    shared = next(p for p in request.config.pluginmanager.get_plugins() if hasattr(p, "pg_bin"))
    assert (shared.pg_bin() / "psql").exists()
