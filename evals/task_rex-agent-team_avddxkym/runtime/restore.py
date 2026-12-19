"""Materialize a reviewed task's replay locally. Never run uploaded code on an SE host."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "task/environment"
LOCK = ASSETS / "replay.json"
INSTALL = runpy.run_path(str(HERE / "install.py"))
digest = INSTALL["digest"]


def destination():
    """Keep different revisions separate, including when a worktree moves."""
    import hashlib

    key = hashlib.sha256()
    for item in (HERE.parent, LOCK, HERE / "install.py", HERE / "restore.py"):
        key.update((str(item) if item.is_dir() else digest(item)).encode())
    return HERE.parent / ".replay" / key.hexdigest()


def verify(root, files):
    """Require a complete, unlinked, unchanged file set before loading the replay."""
    actual = set()
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"Missing or linked replay input directory: {root}")
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"Unexpected replay input: {path}")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if name not in files or digest(path) != files[name]:
                raise ValueError(f"Unrecognized or changed replay input: {name}")
            actual.add(name)
    if actual != files.keys():
        raise ValueError(f"Missing replay inputs: {sorted(files.keys() - actual)}")


def require_images(lock):
    """Restore missing local images, rejecting substitutions and tag collisions."""
    archive = ASSETS / "images/replay.tar"
    spec = lock["archive"]
    if (
        archive.is_symlink()
        or not archive.is_file()
        or digest(archive) != spec["sha256"]
    ):
        raise ValueError("Missing or changed application archive: " + str(archive))
    result = subprocess.check_output(
        [
            "docker",
            "image",
            "ls",
            "--no-trunc",
            "--format",
            "{{.Repository}}:{{.Tag}} {{.ID}}",
        ],
        text=True,
    )
    installed = dict(line.rsplit(" ", 1) for line in result.splitlines())
    for name, expected in spec["tags"].items():
        if name in installed and installed[name] != expected:
            raise ValueError(f"Refusing to replace an unrelated image: {name}")
    if spec["tags"].keys() - installed.keys():
        subprocess.run(["docker", "image", "load", "--input", str(archive)], check=True)
    # Docker archives preserve local image IDs, not registry digest aliases.
    refs = [meta["id"] if "@" in ref else ref for ref, meta in lock["images"].items()]
    ids = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", *refs],
        text=True,
    ).splitlines()
    for (ref, meta), actual in zip(lock["images"].items(), ids, strict=True):
        if actual != meta["id"]:
            raise ValueError(f"Different Docker image installed for {ref}")


def verify_cache(dest, files):
    """Verify immutable files again when a previously populated cache is reused."""
    for name, expected in files.items():
        path = dest / name
        if path.resolve() != path.absolute() or not path.is_file():
            raise ValueError(f"Missing or linked replay file: {name}")
        if name != "service/operator.json":
            if digest(path) != expected:
                raise ValueError(f"Changed cached replay file: {name}")
            continue
        # Only this file is rewritten during installation.
        config = json.loads((ASSETS / INSTALL["member"](name)).read_bytes())
        cached = json.loads(path.read_bytes())
        original = config.get("toolchain_image", config["image"])
        recipe = digest(HERE / "Containerfile")
        label = INSTALL["checkout_label"](original, recipe)
        images = subprocess.check_output(
            [
                "docker",
                "image",
                "ls",
                "--filter",
                "label=" + label,
                "--no-trunc",
                "--quiet",
            ],
            text=True,
        ).splitlines()
        if cached.get("image") not in images:
            raise ValueError("Unrecognized cached checkout image")
        config.update(
            inputs=str(dest / "inputs"),
            map=str(dest / "runtime-map.json"),
            ocr_source=str(dest / "poster.git"),
            toolchain_image=original,
            checkout_recipe=recipe,
        )
        cached.pop("image")
        config.pop("image")
        if cached != config or (dest / "live").readlink() != Path("service"):
            raise ValueError("Changed cached service configuration")


def restore():
    """Publish only after checking the capture and rebuilding the blank workspace."""
    lock = json.loads(LOCK.read_text())
    if lock["version"] != 1:
        raise ValueError("Unsupported replay manifest")
    dest = destination()
    if dest.is_symlink() or dest.parent.is_symlink():
        raise ValueError("Refusing a linked replay cache")
    paths = {INSTALL["member"](name): value for name, value in lock["files"].items()}
    if len(paths) != len(lock["files"]):
        raise ValueError("Duplicate replay paths")
    for name in ("data", "setup"):
        verify(
            ASSETS / name,
            {
                p.relative_to(name).as_posix(): v
                for p, v in paths.items()
                if p.parts[0] == name
            },
        )
    require_images(lock)
    dest.parent.mkdir(mode=0o700, exist_ok=True)
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            root = Path(tmp) / "replay"
            for name, expected in lock["files"].items():
                INSTALL["copy"](ASSETS / INSTALL["member"](name), root / name, expected)
            repo = root / "poster.git"
            subprocess.run(["git", "init", "--bare", "-q", str(repo)], check=True)
            with (root / "ocr/poster.pack").open("rb") as pack:
                subprocess.run(
                    ["git", "-C", str(repo), "index-pack", "--stdin"],
                    stdin=pack,
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
            path = root / "service/operator.json"
            config = json.loads(path.read_text())
            config.update(
                inputs=str(dest / "inputs"),
                map=str(dest / "runtime-map.json"),
                ocr_source=str(dest / "poster.git"),
            )
            if digest(HERE / "Containerfile") != lock["files"]["Containerfile"]:
                raise ValueError("Unmatched toolchain recipe")
            INSTALL["prepare_image"](config, rebuild=True)
            path.write_text(json.dumps(config, indent=2) + "\n")
            (root / "live").symlink_to("service", target_is_directory=True)
            try:
                root.rename(dest)
            except OSError:
                if not dest.is_dir() or dest.is_symlink():
                    raise
    verify_cache(dest, lock["files"])
    return dest / "service"


if __name__ == "__main__":
    os.umask(0o077)
    service = restore()
    runpy.run_path(str(HERE / "check.py"))["check"](service)
