"""Verify the frozen opening supplied with this task. No network or host checkout is used."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

TASK = Path(__file__).resolve().parent
ENV = TASK / "environment"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(repo, *args, data=None, output=None):
    """Never attach credentials to an argument or leave a remote inside the seed."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=data,
        stdout=output or subprocess.PIPE,
        check=True,
    ).stdout


def check_pack(path, expected):
    """A pack's compression and deltas can vary. Verify every expanded Git object ID."""
    with tempfile.TemporaryDirectory() as repo:
        git(repo, "init", "--bare", "-q")
        with path.open("rb") as stream:
            subprocess.run(
                ["git", "-C", repo, "index-pack", "--stdin"],
                stdin=stream,
                stdout=subprocess.DEVNULL,
                check=True,
            )
        ids = git(
            repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)"
        )
        return hashlib.sha256(ids).hexdigest() == expected


def prepare():
    """Validate the same seeds as the rehearsal and the same sources as the build."""
    with tempfile.TemporaryDirectory() as folder:
        runpy.run_path(str(TASK / "rehearse.py"))["validate"](ENV, Path(folder))
    services = ENV / "services"
    runpy.run_path(str(TASK / "build.py"))["verify_dependencies"](services)
    lock = json.loads((services / "api-lock.json").read_text())
    required = json.loads((ENV / "sources.json").read_text())["operator"]
    required["ocr-action.yml"] = lock["ocr_action"]
    for name, expected in required.items():
        path = ENV / "operator_inputs" / name
        if (Path(name).name != name or path.parent.is_symlink() or path.is_symlink()
                or not path.is_file() or digest(path) != expected):
            if name == "ocr-action.yml":
                raise ValueError("Missing or changed OCR action metadata")
            raise ValueError(f"Missing or changed operator input: {name}")


if __name__ == "__main__":
    os.umask(0o077)
    prepare()
    print("Verified opening, operator inputs and service archives in task/environment/")
