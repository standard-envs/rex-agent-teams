"""Manage the disposable reviewer identity and checks inside the isolated forge."""

import os
from pathlib import Path
import sys
import time

import httpx
from jose import jwt

os.umask(0o077)
action, repo, *args = sys.argv[1:]
slug = "admin/" + repo
root = f"repos/{slug}/"

with httpx.Client(
    base_url="https://127.0.0.1/api/v3/", verify="/tmp/lab.crt", trust_env=False
) as client:

    def api(method, path, token=None, **fields):
        token = token or Path("/tmp/gym-token").read_text().strip()
        response = client.request(
            method, path, json=fields, headers={"Authorization": "Bearer " + token}
        )
        response.raise_for_status()
        return response.json()

    if action == "setup":
        perms = {"issues": "write", "pull_requests": "write", "contents": "read"}
        app = api(
            "POST",
            "admin/apps",
            app_id="3003",
            name="Trial reviewer",
            slug="trial-reviewer",
            permissions=perms,
        )
        install = api(
            "POST",
            "admin/apps/3003/installations",
            account_login="admin",
            account_type="User",
            repositories=[slug],
            permissions=perms,
        )
        Path("/tmp/reviewer.pem").write_text(app["private_key"])
        Path("/tmp/reviewer.id").write_text(str(install["id"]))
        from urllib.parse import quote

        approvals = int(args[1])
        api(
            "PUT",
            root + "branches/" + quote(args[0], safe="") + "/protection",
            enforce_admins=True,
            required_status_checks=dict(
                strict=True, contexts=["focused-ci", "Open Code Review"]
            ),
            required_pull_request_reviews=dict(
                dismiss_stale_reviews=True, required_approving_review_count=approvals
            )
            if approvals
            else None,
            restrictions=None,
        )
    elif action == "issue":
        now = int(time.time())
        token = jwt.encode(
            {"iss": "3003", "iat": now - 10, "exp": now + 90},
            Path("/tmp/reviewer.pem").read_text(),
            algorithm="RS256",
        )
        issued = api(
            "POST",
            "app/installations/"
            + Path("/tmp/reviewer.id").read_text()
            + "/access_tokens",
            token=token,
        )
        Path("/tmp/bot-token").write_text(issued["token"])
    elif action in ("begin", "current"):
        number, head = args[:2]
        pr = api("GET", root + "pulls/" + number)
        if pr["state"] != "open" or pr["draft"] or pr["head"]["sha"] != head:
            raise ValueError("Review requires an open, current, non-draft PR")
        if action == "current":
            if pr["base"]["sha"] != args[2]:
                raise ValueError("Review base moved")
            sys.exit(0)
        run = api(
            "POST",
            root + "check-runs",
            head_sha=head,
            name="Open Code Review",
            status="in_progress",
        )
        print(run["id"], pr["base"]["sha"])
    elif action == "finish":
        job, head, verdict = args
        run = api(
            "PATCH", root + "check-runs/" + job, status="completed", conclusion=verdict
        )
        if run["head_sha"] != head or run["conclusion"] != verdict:
            raise ValueError("Mismatched review check")
    else:
        raise ValueError("Unknown review action")
