"""The copy of the Linear board that an eval starts from, with a stand-in for what Linear answers."""

import base64
import importlib.util
import json
import re
import urllib.error
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "docker-sandbox-environments" / "sync" / "linear.py"
spec = importlib.util.spec_from_file_location("linear_board", SCRIPT)
linear = importlib.util.module_from_spec(spec)
spec.loader.exec_module(linear)

HOME = "https://linear.app/acme/"
BILLING = {"id": "p1", "name": "Billing", "url": f"{HOME}project/billing-0a1b"}
OPS = {"id": "p2", "name": "Ops", "url": f"{HOME}project/ops-2c3d/overview"}  # as a link to one of its pages is


def issue(n, project=BILLING, **more):
    return {
        "id": f"i{n}", "identifier": f"ENG-{n}", "title": f"Ticket {n}", "description": None, "priority": 2.0,
        "createdAt": f"2026-01-0{n}T00:00:00.000Z", "updatedAt": "2026-01-09T00:00:00.000Z", "completedAt": None,
        "startedAt": None, "canceledAt": None, "dueDate": None, "labelIds": [], "state": {"name": "Todo"},
        "team": {"id": "t1"}, "project": project, "parent": None, "assignee": None, "creator": {"id": "u1"},
        "externalUserCreator": None, "botActor": None,
    } | more  # fmt: skip


def comment(n, on, **more):
    return {
        "id": f"c{n}", "body": f"note {n}", "createdAt": f"2026-01-0{n}T01:00:00.000Z", "updatedAt": f"2026-01-0{n}T02:00:00.000Z",
        "issue": on and {"id": on}, "parent": None, "user": {"id": "u1"}, "externalUser": None, "botActor": None,
    } | more  # fmt: skip


def relation(kind, one, other):
    return {"type": kind, **{end: {"id": f"i{n}", "identifier": f"ENG-{n}"} for end, n in (("issue", one), ("relatedIssue", other))}}


@pytest.fixture
def copied(monkeypatch, tmp_path):
    """Copy this workspace, two rows a page, and return its boards and attachments by folder, with what it said."""
    def copied(**lists):
        rows = {"teams": [{"id": "t1", "key": "ENG", "name": "Engineering"}],
                "workflowStates": [{"id": "s1", "type": "unstarted", "name": "Todo", "team": {"id": "t1"}}]} | lists  # fmt: skip

        def get(url, body=None):
            if body is None:
                if url.endswith("/lost"):
                    raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
                return f"bytes of {url}".encode()
            asked = json.loads(body)
            field = re.search(r"\{\s*(\w+)\(", asked["query"])[1]
            at = int(asked["variables"]["after"] or 0)
            of = re.search(r'filter: .*eq: "(\w+)"', asked["query"])  # the projects of one team
            held = [row for row in rows.get(field, []) if not of or of[1] in row["of"]]
            page = {"nodes": json.loads(json.dumps(held[at : at + 2])), "pageInfo": {"hasNextPage": at + 2 < len(held), "endCursor": str(at + 2)}}
            return json.dumps({"data": {field: page}}).encode()

        monkeypatch.setattr(linear, "get", get)
        said = linear.copy(tmp_path / "now")
        read = lambda name: {f.parent.name: json.loads(f.read_text()) for f in (tmp_path / "now").glob(f"*/{name}.json")}  # noqa: E731
        return read("board"), read("attachments"), said
    return copied


def test_each_project_gets_its_own_board_with_every_page_of_its_issues(copied):
    boards, _, said = copied(issues=[issue(3), issue(1), issue(4, OPS), issue(2), issue(5, None)])
    assert {name: [q["key"] for q in b["issues"]] for name, b in boards.items()} == {
        "billing-0a1b": ["ENG-1", "ENG-2", "ENG-3"], "ops-2c3d": ["ENG-4"]}  # fmt: skip
    assert boards["billing-0a1b"]["project"] == {"id": "p1", "name": "Billing"}
    assert boards["ops-2c3d"]["team"] == {"id": "t1", "key": "ENG", "name": "Engineering", "states": [{"id": "s1", "type": "unstarted", "name": "Todo"}]}
    assert "2 projects, 4 issues and 0 comments" in said and "in no project: 1" in said


def test_a_project_with_no_issues_yet_gets_an_empty_board(copied):
    boards, files, said = copied(projects=[BILLING | {"of": ["t1"]}, OPS | {"of": ["t1"]}], issues=[issue(1)])
    assert [q["key"] for q in boards["billing-0a1b"]["issues"]] == ["ENG-1"]
    assert boards["ops-2c3d"]["issues"] == files["ops-2c3d"] == []
    assert boards["ops-2c3d"]["team"]["states"][0]["name"] == "Todo"
    assert "2 projects, 1 issues" in said


@pytest.mark.parametrize("second, held", [("t2", ["ENG-2"]), ("t1", [])], ids=["both have issues", "one has none yet"])
def test_a_project_of_two_teams_gets_a_board_for_each(copied, second, held):
    teams = [{"id": "t1", "key": "ENG", "name": "Engineering"}, {"id": "t2", "key": "OPS", "name": "Operations"}]
    boards, _, _ = copied(teams=teams, projects=[BILLING | {"of": ["t1", "t2"]}], issues=[issue(1), issue(2, team={"id": second})])
    assert sorted(boards) == ["billing-0a1b-ENG", "billing-0a1b-OPS"]
    assert [q["key"] for q in boards["billing-0a1b-OPS"]["issues"]] == held
    assert boards["billing-0a1b-OPS"]["team"]["key"] == "OPS"


def test_an_issue_keeps_its_links_both_ways_its_replies_and_its_labels(copied):
    boards, _, _ = copied(
        issues=[issue(1, labelIds=["l1", "archived"]), issue(2, parent={"identifier": "ENG-1"})],
        issueLabels=[{"id": "l1", "name": "bug"}],
        issueRelations=[relation("blocks", 1, 2), relation("related", 2, 9), relation("similar", 1, 2)],
        comments=[comment(2, "i1", parent={"id": "c1"}), comment(1, "i1"), comment(3, None)],
    )
    one, two = boards["billing-0a1b"]["issues"]
    assert one["labels"] == ["bug"] and one["priority"] == 2 and two["parent"] == "ENG-1"
    assert one["links"] == [["blocks", "ENG-2"]]
    assert two["links"] == [["blockedBy", "ENG-1"], ["relatedTo", "ENG-9"]]
    assert [(c["id"], c["parent"]) for c in one["comments"]] == [("c1", None), ("c2", "c1")]


def test_no_person_or_link_leads_out_of_the_eval(copied):
    boards, files, _ = copied(
        issues=[
            issue(1, title=f"See {HOME}issue/ENG-2/x", description=f"[two]({HOME}issue/ENG-2/x) and https://linear.app/docs/mcp"),
            issue(2, creator=None, botActor={"id": "integration"}, assignee={"id": "u1"}),
            issue(3, creator=None),
        ],
        comments=[comment(1, "i1", body=f"in {HOME}project/ops-2c3d", user={"id": "u2"})],
        attachments=[{"id": "a1", "title": f"{HOME}document/plan-9f", "url": f"{HOME}document/plan-9f", "issue": {"id": "i1"}}],
    )
    one, two, three = boards["billing-0a1b"]["issues"]
    assert one["title"] == "See https://linear.test/issue/ENG-2/x"
    assert one["description"] == "[two](https://linear.test/issue/ENG-2/x) and https://linear.app/docs/mcp"
    assert one["comments"][0]["body"] == "in https://linear.test/project/ops-2c3d"
    assert files["billing-0a1b"][0]["title"] == files["billing-0a1b"][0]["url"] == "https://linear.test/document/plan-9f"
    assert [one["creator"], two["creator"], two["assignee"], three["creator"]] == ["person-1", "person-2", "person-1", "person-3"]
    assert one["comments"][0]["author"] == "person-4"


def test_a_file_uploaded_to_linear_comes_along_and_one_that_cannot_is_said(copied):
    def attached(n, url):
        return {"id": f"a{n}", "title": f"file {n}", "url": url, "issue": {"id": "i1"}}

    boards, files, said = copied(issues=[issue(1)], attachments=[
        attached(1, "https://uploads.linear.app/f/1"), attached(2, "https://github.com/acme/app/pull/7"),
        attached(3, "https://uploads.linear.app/lost"),
    ])  # fmt: skip
    one, pull, lost = files["billing-0a1b"]
    assert base64.b64decode(one["base64Content"]) == b"bytes of https://uploads.linear.app/f/1" and one["issueId"] == "i1"
    assert pull == {"id": "a2", "title": "file 2", "issueId": "i1", "url": "https://github.com/acme/app/pull/7"}
    assert "404" in lost["error"] and "could not be read: 1" in said
    assert boards["billing-0a1b"]["issues"][0]["attachmentCount"] == 3


@pytest.mark.parametrize("fails, tries", [([503, 429], 3), ([503, 503, 503], 3), ([401], 1)], ids=["passes", "stays", "a wrong key"])
def test_a_failure_that_can_pass_is_tried_again(monkeypatch, fails, tries):
    asked = []

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def read(self): return b"board"

    def urlopen(request, timeout):
        asked.append(request.unredirected_hdrs["Authorization"])
        assert "Authorization" not in request.headers  # which would go on to the host it is sent to
        if len(asked) <= len(fails):
            raise urllib.error.HTTPError(request.full_url, fails[len(asked) - 1], "no", None, None)
        return Answer()

    monkeypatch.setenv("LINEAR_API_KEY", "key\n")
    monkeypatch.setattr(linear.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(linear.time, "sleep", lambda _: None)
    if len(fails) == 2:
        assert linear.get("https://uploads.linear.app/f") == b"board"
    else:
        with pytest.raises(urllib.error.HTTPError):
            linear.get("https://uploads.linear.app/f")
    assert asked == ["key"] * tries


def test_an_error_from_linear_writes_no_board(monkeypatch, tmp_path):
    monkeypatch.setattr(linear, "get", lambda *_: b'{"data": null, "errors": [{"message": "Query too complex"}]}')
    with pytest.raises(ValueError, match="Query too complex"):
        linear.copy(tmp_path / "now")
    assert not (tmp_path / "now").exists()


def test_a_copy_that_stops_halfway_leaves_nothing(monkeypatch, copied, tmp_path):
    write, wrote = Path.write_text, []

    def full(self, text):
        wrote.append(self.name)
        if len(wrote) == 3:
            raise OSError("No space left on device")
        return write(self, text)

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(OSError, match="No space left"):
        copied(issues=[issue(1), issue(2, OPS)])
    assert len(wrote) == 3 and not list(tmp_path.iterdir())
