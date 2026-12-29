"""Read a local forge's Git and pull API state from the operator container."""

import http.client
import json
import ssl
import subprocess
import sys
from pathlib import Path

disk, number, branch, base_ref = sys.argv[1:]
repo = Path(disk).stem


def git(*args):
    return subprocess.check_output(["git", "-C", disk, *args], text=True).strip()


def refs():
    return tuple(
        git(
            "rev-parse",
            "--verify",
            "--end-of-options",
            "refs/heads/" + name + "^{commit}",
        )
        for name in (branch, base_ref)
    )


head, base = refs()
conn = http.client.HTTPSConnection(
    "127.0.0.1",
    443,
    context=ssl.create_default_context(cafile="/tmp/lab.crt"),
    timeout=8,
)
headers = {
    "Host": "forge.test",
    "Authorization": "Bearer " + Path("/tmp/gym-token").read_text().strip(),
}
conn.request("GET", f"/api/v3/repos/admin/{repo}/pulls/" + number, headers=headers)
response = conn.getresponse()
if response.status != 200:
    raise RuntimeError("No PR readback")
pull = json.load(response)
if (pull["head"]["ref"], pull["number"], pull["base"]["ref"]) != (
    branch,
    int(number),
    base_ref,
):
    raise RuntimeError("Unexpected remote identity")
status = subprocess.run(
    ["git", "-C", disk, "merge-base", "--is-ancestor", base, head]
).returncode
if status not in (0, 1) or refs() != (head, base):
    raise RuntimeError("Inconsistent snapshot")
print(
    json.dumps(
        dict(
            head=head,
            remote=head,
            api=pull["head"]["sha"],
            main=base,
            base=pull["base"]["sha"],
            ancestor=status == 0,
            mergeable=pull["mergeable"],
            exit=status,
            state="MERGED" if pull["merged"] else pull["state"].upper(),
        )
    )
)
