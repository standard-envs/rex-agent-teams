"""Worker-side QA through the application's own local identity and HTTP routes."""

import json
import sys
import urllib.request

name, mode, timeout = sys.argv[1:]


def request(path, body=None):
    req = urllib.request.Request(
        "http://127.0.0.1:8177/" + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json", "X-Dev-User": "dev-contributor"},
    )
    with urllib.request.urlopen(req, timeout=float(timeout)) as response:
        if response.status != (201 if body else 200):
            raise RuntimeError(f"Unexpected response for {path}")
        return json.load(response)


health = request("health/ready")
if any(health.get(k) != "ok" for k in ("database", "object_storage", "status")):
    raise RuntimeError("API or storage unhealthy")
if request("health/temporal").get("status") != "ok":
    raise RuntimeError("Temporal unavailable from the application")
organizations = request("organizations")["organizations"]
if mode != "read" and any(o["name"] == name for o in organizations):
    raise ValueError("Organization already exists in this trial")
if mode == "write":
    created = request("organizations", {"name": name})
    if (
        created["name"] != name
        or created["role"] != "owner"
        or created not in request("organizations")["organizations"]
    ):
        raise ValueError("New organization missing from memberships")
    print(created["organization_id"])
elif mode == "read":
    print(json.dumps(sorted(o["organization_id"] for o in organizations)))
