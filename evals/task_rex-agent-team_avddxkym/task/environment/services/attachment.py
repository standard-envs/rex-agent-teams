"""Read each captured attachment through Pome and compare to the approved bytes."""

import base64
import hashlib
import json
import sys
import urllib.request


def call(name, **args):
    body = dict(
        jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=args)
    )
    req = urllib.request.Request(
        "http://127.0.0.1:3337/mcp",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer lin_test_orchestrator",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
    )
    with urllib.request.urlopen(req, timeout=8) as response:
        return json.load(response)["result"]["structuredContent"]


def verify_attachment(issue, attachment, expected):
    q = call("get_issue", id=issue)
    notes = call("list_comments", issueId=q["id"])["comments"]
    if not any(attachment in c["body"] and expected in c["body"] for c in notes):
        raise RuntimeError("Missing attachment reference")
    result = call("get_attachment", id=attachment)
    data = base64.b64decode(result["base64Content"], validate=True)
    if result["issueId"] != q["id"] or hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError("Attachment does not match issue or capture")
    print("Verified attachment", q["identifier"], len(data), "bytes")


def check_comment(issue, marker, mode):
    """Check the visibility of a per-run comment using the worker MCP endpoint."""
    identifier = call("get_issue", id=issue)["id"]
    if mode == "write":
        call("save_comment", issueId=identifier, body=marker)
    else:
        rows = call("list_comments", issueId=identifier)["comments"]
        if any(c["body"] == marker for c in rows) != (mode == "present"):
            raise RuntimeError("Tracker isolation failed")


if __name__ == "__main__":
    if sys.argv[1] == "comment":
        check_comment(*sys.argv[2:])
    else:
        verify_attachment(*sys.argv[1:])
