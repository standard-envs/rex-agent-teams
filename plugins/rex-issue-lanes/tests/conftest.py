"""Fake `gh` for the pr_round tests.

`gh_env` puts an executable named `gh` first on PATH. It appends every call
(argv and stdin) to calls.jsonl and answers from a canned config.json chosen by
argv, so no test ever reaches GitHub. The config can make chosen replies or
resolves fail.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

# rex-agent-team's throwaway Postgres cluster, and its guard against the real one
_path = Path(__file__).resolve().parents[2] / "rex-agent-team" / "tests" / "conftest.py"
_spec = importlib.util.spec_from_file_location("agent_team_conftest", _path)
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)
no_real_postgres, no_inherited_lane_env, pg_cluster = (
    _shared.no_real_postgres,
    _shared.no_inherited_lane_env,
    _shared.pg_cluster,
)
pg_dsn, pg_psql = _shared.pg_dsn, _shared.pg_psql

FAKE_GH = """#!{python}
import json, sys
from pathlib import Path

HERE = Path(__file__).parent
argv = sys.argv[1:]
stdin = "" if sys.stdin.isatty() else sys.stdin.read()
with (HERE / "calls.jsonl").open("a") as log:
    log.write(json.dumps({{"argv": argv, "stdin": stdin}}) + "\\n")
cfg = json.loads((HERE / "config.json").read_text())


def arg(prefix):
    for a in argv:
        if a.startswith(prefix):
            return a[len(prefix):]
    return None


def fail(msg):
    sys.stderr.write(msg + "\\n")
    sys.exit(1)


if argv[:2] == ["repo", "view"]:
    print("octo/demo")
elif argv[:2] == ["pr", "view"]:
    print(json.dumps(cfg["pr_view"]))
elif argv[:2] == ["api", "graphql"]:
    query = arg("query=")
    if "reviewThreads" in query:
        # the real query must paginate: a variable declared and used as `after`
        assert "$cursor: String" in query and "after: $cursor" in query, "no pagination"
        if cfg.get("graphql_errors"):
            print(json.dumps({{"data": None, "errors": [{{"message": cfg["graphql_errors"]}}]}}))
            sys.exit(0)
        page = 1 if arg("cursor=") else 0
        pages = cfg["thread_pages"]
        nodes = pages[page]
        more = page + 1 < len(pages)
        end = "CUR%d" % page
        if cfg.get("loop_cursor"):
            more, end = True, "SAME"
        print(json.dumps({{"data": {{"repository": {{"pullRequest": {{"reviewThreads": {{
            "pageInfo": {{"hasNextPage": more, "endCursor": end}},
            "nodes": nodes}}}}}}}}}}))
    elif "resolveReviewThread" in query:
        tid = arg("threadId=")
        if tid in cfg.get("fail_resolve", []):
            fail("GraphQL: Could not resolve thread")
        thread = None
        if tid not in cfg.get("resolve_null", []):
            thread = {{"id": tid, "isResolved": tid not in cfg.get("resolve_false", [])}}
        print(json.dumps({{"data": {{"resolveReviewThread": {{"thread": thread}}}}}}))
    else:
        fail("unexpected graphql")
elif argv[:2] == ["api", "--paginate"] and argv[2].endswith("/reviews"):
    posted = 0
    for line in (HERE / "calls.jsonl").read_text().splitlines():
        if json.loads(line)["argv"][:3] == ["api", "-X", "POST"]:
            posted += 1
    broken_after = cfg.get("fail_reviews_after_replies")
    if broken_after is not None and posted >= broken_after:
        fail("gh: HTTP 502 (reviews)")
    after = cfg.get("pending_after_replies")
    if cfg.get("pending_initial") or (after is not None and posted >= after):
        print("PRR_pending_1")
elif argv[:3] == ["api", "-X", "POST"] and argv[3].endswith("/replies"):
    root = argv[3].split("/")[-2]
    if root in cfg.get("fail_reply", []):
        fail("gh: Validation Failed (HTTP 422)")
    print(json.dumps({{"html_url": "https://github.com/octo/demo/pull/7#discussion_r" + root}}))
else:
    fail("fake gh: unhandled " + " ".join(argv))
"""


@dataclass
class GhEnv:
    root: Path

    def configure(self, **cfg) -> None:
        (self.root / "config.json").write_text(json.dumps(cfg))

    @property
    def calls(self) -> list[dict]:
        log = self.root / "calls.jsonl"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]


@pytest.fixture
def gh_env(tmp_path, monkeypatch) -> GhEnv:
    root = tmp_path / "fakegh"
    root.mkdir()
    exe = root / "gh"
    exe.write_text(FAKE_GH.format(python=sys.executable))
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{root}:{__import__('os').environ['PATH']}")
    env = GhEnv(root)
    env.configure(thread_pages=[[]], pr_view={})
    return env


def make_thread(
    tid,
    *,
    resolved=False,
    outdated=False,
    path="src/a.py",
    line=10,
    comments=None,
    root=None,
):
    """A thread node; `root` sets the first comment's databaseId, and a comment
    author of None models a deleted user."""
    comments = comments or [("alice", "Please rename this.")]
    first_id = root if root is not None else 1000 + int(tid[-1]) * 10
    return {
        "id": tid,
        "isResolved": resolved,
        "isOutdated": outdated,
        "path": path,
        "line": line,
        "comments": {
            "totalCount": len(comments),
            "nodes": [
                {
                    "id": f"C_{tid}_{i}",
                    "databaseId": first_id + i,
                    "author": {"login": who} if who else None,
                    "body": body,
                    "createdAt": "2026-11-01T00:00:00Z",
                    "url": f"https://github.com/octo/demo/pull/7#c{i}",
                }
                for i, (who, body) in enumerate(comments)
            ],
        },
    }


@pytest.fixture(autouse=True)
def no_named_person(monkeypatch):
    """The person is `user` in every test unless the test names them (human.py)."""
    monkeypatch.delenv("AGENT_TEAM_HUMAN", raising=False)
