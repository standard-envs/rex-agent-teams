"""Copy a Linear workspace as it stands, for evals to start from or score against: linear.py <new folder>

The folder appears once the copy is whole. Each project gets a folder in it, named as in the project's link (with the
team's key after it, one for each team, when teams share the project), with
  board.json        the project, its team's statuses, and its issues with their links to each other and their comments
  attachments.json  what is attached to those issues, with the file itself when it was uploaded to Linear
which are the two files trace-to-skill's rex-agent-teams gym loads into its Linear stand-in. People are person-1,
person-2 and so on, and links into the workspace go to linear.test, so no team in an eval is sent to the real board.
Left out: archived issues, issues in no project, and documents. $LINEAR_API_KEY is a key that can read.
"""

import base64
import http.client
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("LINEAR_API_URL") or "https://api.linear.app/graphql"
UPLOADS = "https://uploads.linear.app/"
DATES = ("createdAt", "updatedAt", "completedAt", "startedAt", "canceledAt", "dueDate")
ISSUE = f"""id identifier title description priority {" ".join(DATES)} labelIds state {{ name }} team {{ id }}
    project {{ id name url }} parent {{ identifier }} assignee {{ id }}
    creator {{ id }} externalUserCreator {{ id }} botActor {{ id: type }}"""
COMMENT = """id body createdAt updatedAt issue { id } parent { id }
    user { id } externalUser { id } botActor { id: type }"""
# A relation is kept once in Linear, and shown on both issues: its name on the one it is from, and on the other.
LINKS = {"blocks": ("blocks", "blockedBy"), "related": ("relatedTo", "relatedTo"), "duplicate": ("duplicateOf", "duplicatedBy")}


def get(url: str, body: bytes | None = None) -> bytes:
    """What Linear answers. A failure that can pass is tried twice more: a board as it stood can't be read later."""
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    request.add_unredirected_header("Authorization", os.environ["LINEAR_API_KEY"].strip())  # not sent on to another host
    for wait in (2, 20, None):
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                return answer.read()
        except (OSError, http.client.HTTPException) as error:
            if wait is None or getattr(error, "code", 500) in (400, 401, 403, 404):
                raise
            time.sleep(wait)


def every(field: str, nodes: str, only: str = "") -> list[dict]:
    """Every row of one of Linear's lists, or of those a filter lets through, 250 a page, the most it gives."""
    rows, after = [], None
    while True:
        query = f"""query($after: String) {{ {field}(first: 250, after: $after{only}) {{
            nodes {{ {nodes} }} pageInfo {{ hasNextPage endCursor }} }} }}"""
        answer = json.loads(get(API, json.dumps({"query": query, "variables": {"after": after}}).encode()))
        if answer.get("errors"):
            raise ValueError(answer["errors"][0]["message"])
        page = answer["data"][field]
        rows += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return rows
        after = page["pageInfo"]["endCursor"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def copy(folder: Path) -> str:
    """Write every project's two files, once all of them are read, and say what they hold."""
    start, people, homes = now(), {}, set()

    def person(*who: dict | None) -> str | None:
        one = next((w for w in who if w), None)
        return one and people.setdefault(one["id"], f"person-{len(people) + 1}")

    def text(words: str | None) -> str | None:
        for home in homes:
            words = words and words.replace(home, "https://linear.test/")
        return words

    teams = {t["id"]: t | {"states": []} for t in every("teams", "id key name")}
    for state in every("workflowStates", "id type name team { id }"):
        if team := teams.get(state.pop("team")["id"]):
            team["states"].append(state)
    labels = {label["id"]: label["name"] for label in every("issueLabels", "id name")}
    found = sorted(every("issues", ISSUE), key=lambda q: q["createdAt"])
    homes |= {q["project"]["url"].split("project/")[0] for q in found if q["project"]}
    issues, boards = {}, {}
    for team in teams:  # a project is a board for each of its teams, with or without issues yet
        for p in every("projects", "id name url", f', filter: {{accessibleTeams: {{some: {{id: {{eq: "{team}"}}}}}}}}'):
            boards[p["id"], team] = (p, [])
    for q in found:
        if not q["project"]:
            continue
        issues[q["id"]] = {
            "key": q["identifier"], "id": q["id"], "title": text(q["title"]), "description": text(q["description"]),
            "status": q["state"]["name"], "priority": int(q["priority"]),
            # The stand-in takes no issue without a creator, and Linear forgets one whose account is gone.
            "creator": person(q["creator"], q["externalUserCreator"], q["botActor"], {"id": "gone"}),
            "assignee": person(q["assignee"]), "labels": [labels[i] for i in q["labelIds"] if i in labels],
            "parent": q["parent"] and q["parent"]["identifier"], **{d: q[d] for d in DATES},
            "links": [], "attachmentCount": 0, "comments": [],
        }  # fmt: skip
        boards.setdefault((q["project"]["id"], q["team"]["id"]), (q["project"], []))[1].append(issues[q["id"]])
    for c in sorted(every("comments", COMMENT), key=lambda c: c["createdAt"]):
        if q := issues.get((c["issue"] or {}).get("id")):
            q["comments"].append({
                "id": c["id"], "author": person(c["user"], c["externalUser"], c["botActor"]), "body": text(c["body"]),
                "createdAt": c["createdAt"], "updatedAt": c["updatedAt"], "parent": c["parent"] and c["parent"]["id"],
            })  # fmt: skip
    for r in every("issueRelations", "type issue { id identifier } relatedIssue { id identifier }"):
        ends = (r["issue"], r["relatedIssue"])
        for kind, one, other in zip(LINKS.get(r["type"], ()), ends, ends[::-1]):
            if q := issues.get(one["id"]):
                q["links"].append([kind, other["identifier"]])
    files, lost = {}, 0
    for a in every("attachments", "id title url issue { id }"):
        if not (q := issues.get(a["issue"]["id"])):
            continue
        q["attachmentCount"] += 1
        row = {"id": a["id"], "title": text(a["title"]), "issueId": q["id"], "url": text(a["url"])}
        if a["url"].startswith(UPLOADS):
            try:
                row["base64Content"] = base64.b64encode(get(a["url"])).decode()
            except (OSError, http.client.HTTPException) as error:
                row["error"], lost = str(error), lost + 1
        files.setdefault(q["id"], []).append(row)
    end = now()
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".linear-", dir=folder.parent) as part:
        whole = Path(part, "whole")
        whole.mkdir()
        for (project, team), (about, rows) in boards.items():
            name = about["url"].split("/project/")[1].split("/")[0]
            if sum(p == project for p, _ in boards) > 1:
                name += "-" + teams[team]["key"]
            (whole / name).mkdir()
            board = {"project": {"id": project, "name": about["name"]}, "team": teams[team], "captured": [start, end], "issues": rows}
            attached = [f for q in rows for f in files.get(q["id"], [])]
            for file, held in (("board.json", board), ("attachments.json", attached)):
                (whole / name / file).write_text(json.dumps(held, indent=1, ensure_ascii=False) + "\n")
        whole.rename(folder)
    comments = sum(len(q["comments"]) for q in issues.values())
    said = f"{len({project for project, _ in boards})} projects, {len(issues)} issues and {comments} comments, in {folder}"
    if loose := len(found) - len(issues):
        said += f". Left out, in no project: {loose}"
    if lost:
        said += f". Attached files that could not be read: {lost} (attachments.json says why)"
    return said


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.environ.get("LINEAR_API_KEY", "").strip():
        sys.exit(__doc__)
    os.umask(0o077)
    try:
        print(f"Linear board copied: {copy(Path(sys.argv[1]))}")
    except (OSError, http.client.HTTPException, ValueError) as error:
        why = re.sub(r"\s+", " ", error.read().decode(errors="replace"))[:300] if isinstance(error, urllib.error.HTTPError) else ""
        sys.exit(f"lane: the Linear board could not be copied: {error} {why}".rstrip())
