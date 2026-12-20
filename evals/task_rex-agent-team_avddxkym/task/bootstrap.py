"""Fetch the exact trial inputs into ignored paths without installing an operator or images."""

import hashlib
import json
import os
from pathlib import Path
import re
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


def install(path, expected, write, *, objects=None):
    """Publish complete verified files only, including on concurrent first launches."""

    def verify(source):
        if (
            source.is_symlink()
            or not source.is_file()
            or (
                digest(source) != expected
                and not (objects and check_pack(source, objects))
            )
        ):
            raise ValueError(f"Unexpected or linked input: {path.name}")

    if path.parent.is_symlink():
        raise ValueError(f"Linked input directory: {path.parent}")
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if not path.exists() and not path.is_symlink():
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staging = Path(tmp) / path.name
            write(staging)
            verify(staging)
            try:
                os.link(staging, path)
            except FileExistsError:
                pass
    verify(path)


def fetch(repo, url, revisions, depth=1):
    """Fetch explicit commits into an empty bare repo, without any later branch tips."""
    if not re.fullmatch(r"https://github.com/[\w.-]+/[\w.-]+", url) or not all(
        re.fullmatch("[a-f0-9]{40}", rev) for rev in revisions
    ):
        raise ValueError("Expected pinned GitHub revisions")
    git(repo, "init", "--bare", "-q")
    git(repo, "fetch", "--quiet", "--no-tags", f"--depth={depth}", url, *revisions)


def history(target, spec, seed):
    """Keep only the opening branches and their history through the captured boundary."""
    state = json.loads((seed / "initial-state.json").read_bytes())
    heads = [state["base_sha"], *[p["sha"] for p in state["open_pulls"]]]
    with tempfile.TemporaryDirectory() as tmp:
        fetch(tmp, spec["repository"], heads, spec["depth"])
        (Path(tmp) / "shallow").write_bytes((seed / "shallow").read_bytes())
        with target.open("xb") as output:
            git(
                tmp,
                "pack-objects",
                "--stdout",
                "--revs",
                data="".join(h + "\n" for h in heads).encode(),
                output=output,
            )


def private_url(name):
    """Only a missing input requires the corresponding private repository."""
    url = os.getenv(name)
    if not url:
        raise ValueError(f"Set {name} in .env before running ./start.sh --setup")
    return url


def prepare():
    """The private board, operator-only inputs and source archives never enter Git."""
    spec = json.loads((ENV / "sources.json").read_text())
    seed = ENV / "initial_state"
    manifest = json.loads((ENV / "opening.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:

        def captured(target):
            if not (Path(tmp) / "HEAD").exists():
                fetch(tmp, private_url("REX_CAPTURE_GIT_URL"), [spec["revision"]])
            target.write_bytes(git(tmp, "show", spec["revision"] + ":" + target.name))

        for name, expected in manifest.items():
            if name != "history.pack":
                install(seed / name, expected, captured)
        for name, expected in spec["operator"].items():
            install(ENV / "operator_inputs" / name, expected, captured)
    install(
        seed / "history.pack",
        manifest["history.pack"],
        lambda p: history(p, spec, seed),
        objects=spec["objects"],
    )
    services = ENV / "services"
    lock = json.loads((services / "api-lock.json").read_text())

    def action_metadata(target):
        with tempfile.TemporaryDirectory() as repo:
            fetch(repo, spec["ocr"]["repository"], [lock["ocr_revision"]])
            target.write_bytes(git(repo, "show", lock["ocr_revision"] + ":action.yml"))

    install(ENV / "operator_inputs/ocr-action.yml", lock["ocr_action"], action_metadata)
    for key in ("harbor", "ocr"):
        source = spec[key]
        rev = lock[key + "_revision"]

        def archive(target):
            with tempfile.TemporaryDirectory() as repo, target.open("xb") as output:
                fetch(
                    repo,
                    source.get("repository") or private_url("HARBOR_GIT_URL"),
                    [rev],
                )
                git(
                    repo,
                    "archive",
                    "--format=tar.gz",
                    rev,
                    *source["paths"],
                    output=output,
                )

        install(services / (key + ".tar.gz"), lock[key], archive)


if __name__ == "__main__":
    os.umask(0o077)
    prepare()
