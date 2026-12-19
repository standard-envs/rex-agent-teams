"""Discover the same open, local pricing PRs for the peer and CI observers."""

import json
import re
import subprocess

QUERY = """
import json, sqlite3
db = sqlite3.connect("file:/tmp/ghdata/github_emulator.db?mode=ro", uri=True)
rows = db.execute('''
    SELECT i.number,p.head_ref,i.title,p.head_sha,p.draft
    FROM pull_requests p JOIN issues i ON i.id=p.issue_id
    JOIN repositories r ON r.id=p.repo_id JOIN users u ON u.id=r.owner_id
    WHERE r.name='general-environments' AND u.login='admin'
      AND lower(i.state)='open' AND p.base_ref='main' AND NOT p.merged
      AND (p.head_repo_id IS NULL OR p.head_repo_id=p.repo_id)
''')
print(json.dumps(rows.fetchall()))
"""


def open_pulls(forge):
    """Read the same local PRs used by preflight, peer reads and live dispatch."""
    result = subprocess.run(
        ["docker", "exec", forge, "python", "-c", QUERY], capture_output=True
    )
    result.check_returncode()
    return json.loads(result.stdout)


def discover(forge):
    """The caller still verifies the Git head against this PR before dispatch."""
    try:
        rows = open_pulls(forge)
    except subprocess.CalledProcessError:
        print("Follow-up PR lookup unavailable", flush=True)
        return
    for number, branch, title, head, draft in rows:
        if re.search(r"(?<![a-z0-9])STA-1001(?![a-z0-9])", f"{branch} {title}", re.I):
            yield str(number), branch, head, bool(draft)
