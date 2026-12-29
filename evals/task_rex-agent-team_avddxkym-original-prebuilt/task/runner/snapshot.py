"""Read a local forge's Git and pull API state from the operator container."""

import http.client
import json
import ssl
import subprocess
import sys
from pathlib import Path

disk, number, branch, *rest = sys.argv[1:]
if len(rest) > 1:
    raise RuntimeError("Unexpected snapshot arguments")
expected_base = rest[0] if rest else None
repo = Path(disk).stem


def git(*args):
    return subprocess.check_output(["git", "-C", disk, *args], text=True).strip()


def fetch_pull():
    conn = http.client.HTTPSConnection(
        "127.0.0.1",
        443,
        context=ssl.create_default_context(cafile="/tmp/lab.crt"),
        timeout=8,
    )
    try:
        headers = {
            "Host": "forge.test",
            "Authorization": "Bearer " + Path("/tmp/gym-token").read_text().strip(),
        }
        conn.request("GET", f"/api/v3/repos/admin/{repo}/pulls/" + number, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError("No PR readback")
        return json.load(response)
    finally:
        conn.close()


def refs(target_base):
    return tuple(
        git(
            "rev-parse",
            "--verify",
            "--end-of-options",
            "refs/heads/" + name + "^{commit}",
        )
        for name in (branch, target_base)
    )


base_ref = expected_base if expected_base is not None else fetch_pull()["base"]["ref"]
if (
    not isinstance(base_ref, str)
    or not base_ref
    or subprocess.run(
        ["git", "-C", disk, "check-ref-format", "refs/heads/" + base_ref]
    ).returncode
    != 0
):
    raise RuntimeError("Invalid base branch")

head, base = refs(base_ref)
pull = fetch_pull()
if (pull["head"]["ref"], pull["number"], pull["base"]["ref"]) != (
    branch,
    int(number),
    base_ref,
):
    raise RuntimeError("Unexpected remote identity")
status = subprocess.run(
    ["git", "-C", disk, "merge-base", "--is-ancestor", base, head]
).returncode
if status not in (0, 1) or refs(base_ref) != (head, base):
    raise RuntimeError("Inconsistent snapshot")
print(
    json.dumps(
        dict(
            head=head,
            remote=head,
            api=pull["head"]["sha"],
            base_ref=base_ref,
            main=base,
            base=pull["base"]["sha"],
            ancestor=status == 0,
            mergeable=pull["mergeable"],
            exit=status,
            state="MERGED" if pull["merged"] else pull["state"].upper(),
        )
    )
)
