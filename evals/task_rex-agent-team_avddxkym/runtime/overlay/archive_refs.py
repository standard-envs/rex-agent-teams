"""Save local commits from the disposable lane, even if a ticket never gets a PR.

Bundles are private, untrusted trial output, not proof of landing or permission.
They depend on the starting repository. Never check them out in the operator.
"""

import json
from pathlib import Path
import re
import subprocess
import sys
import time


def snapshot(lane, folder, base):
    """Read local branches descended from the opening SHA. Check each bundle's advertised head."""
    git = [
        "docker",
        "exec",
        "-u",
        "agent",
        "-e",
        "GIT_OPTIONAL_LOCKS=0",
        lane,
        "git",
        "--no-replace-objects",
        "-C",
        "/workspace",
    ]
    output = subprocess.check_output(
        [*git, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads/"]
    )
    for line in output.decode().splitlines():
        sha, ref = line.split(" ", 1)
        if (
            not ref.startswith("refs/heads/")
            or not re.fullmatch("[0-9a-f]{40}", sha)
            or sha == base
        ):
            continue
        dest = folder / (sha + ".bundle")
        if dest.exists():
            continue
        if subprocess.run([*git, "merge-base", "--is-ancestor", base, sha]).returncode:
            continue
        part = dest.with_suffix(".partial")
        with part.open("wb") as stream:
            result = subprocess.run(
                [*git, "bundle", "create", "-", ref, "^" + base], stdout=stream
            )
        if not result.returncode:
            with part.open("rb") as stream:
                # Read the textual bundle header only. No host Git process touches trial content.
                for header in stream:
                    if header == b"\n":
                        break
                    if header == (sha + " " + ref + "\n").encode():
                        part.replace(dest)
                        print(
                            json.dumps(
                                dict(
                                    lane=lane,
                                    base=base,
                                    head=sha,
                                    ref=ref,
                                    at=time.time(),
                                )
                            ),
                            flush=True,
                        )
                        break
        part.unlink(missing_ok=True)


def main(lane, native):
    if (
        not re.fullmatch("th_task-[a-z0-9]+-env-[a-f0-9]+_lane", lane)
        or lane.split("-")[1] != native.parent.name[6:].lower()
    ):
        raise ValueError("Lane does not match job")
    root = Path(__file__).resolve().parent
    config = json.loads((root / "service/operator.json").read_text())
    base = json.loads((Path(config["inputs"]) / "initial-state.json").read_text())[
        "base_sha"
    ]
    if not re.fullmatch("[a-f0-9]{40}", base):
        raise ValueError("Invalid starting revision")
    folder = native / "commits"
    folder.mkdir(mode=0o700, exist_ok=True)
    while (
        not (native / "teardown.log").exists()
        and not (native.parent / "result.json").exists()
    ):
        snapshot(lane, folder, base)
        time.sleep(10)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]).resolve())
