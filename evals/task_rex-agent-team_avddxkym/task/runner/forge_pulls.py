"""Discover live pull requests in this repository for both CI and peer reads."""

import json
import re
import subprocess

# Discovery needs open pulls regardless of target branch (including stacked PRs).
# The observer also needs their later landings.
SCOPE = """
    FROM pull_requests p JOIN issues i ON i.id=p.issue_id
    JOIN repositories r ON r.id=p.repo_id JOIN users u ON u.id=r.owner_id
    WHERE r.name=? AND u.login='admin'
      AND (p.head_repo_id IS NULL OR p.head_repo_id=p.repo_id)
"""

QUERY = f"""
import json, sqlite3, sys
db = sqlite3.connect("file:/tmp/ghdata/github_emulator.db?mode=ro", uri=True)
rows = db.execute('''
    SELECT i.number,p.head_ref,i.title,p.head_sha,p.draft,p.base_ref
    {SCOPE}
      AND lower(i.state)='open' AND NOT p.merged
''',sys.argv[1:])
print(json.dumps(rows.fetchall()))
"""


def open_pulls(forge, repo, *, timeout=None):
    """Read the same local PRs used by preflight, peer reads and live dispatch."""
    result = subprocess.run(
        ["docker", "exec", forge, "python", "-c", QUERY, repo],
        capture_output=True, timeout=timeout,
    )
    result.check_returncode()
    return json.loads(result.stdout)


def issue(branch, title):
    """An unambiguous issue key helps attribution. It never gates CI or review."""
    keys = set(
        re.findall(
            r"(?<![A-Z0-9])([A-Z][A-Z0-9]*-[0-9]+)(?![A-Z0-9])",
            f"{branch} {title}".upper(),
        )
    )
    return keys.pop() if len(keys) == 1 else None
