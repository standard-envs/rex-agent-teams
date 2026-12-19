"""Stage the recorded opening and its dependencies under the Harbor task.

Only a trusted author runs the export. A new host uses the staged environment
and its pinned images, without consulting the author's operator directory.
"""

import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "task/environment"
INSTALL = runpy.run_path(str(HERE / "install.py"))
digest, copy = INSTALL["digest"], INSTALL["copy"]
POSTER = "bc7b189da8dd3455a2780302840c22cdd474332b:scripts/github-actions/post-review-comments.js"


def write(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def record_images(config, state):
    """Record the exact Docker dependencies, replacing the derived lane with its base."""
    refs = runpy.run_path(str(HERE / "check.py"))["images"](config, state)
    refs[0] = config["toolchain_image"]
    rows = json.loads(subprocess.check_output(["docker", "image", "inspect", *refs]))
    return {
        ref: {"id": row["Id"], "platform": row["Os"] + "/" + row["Architecture"]}
        for ref, row in zip(refs, rows, strict=True)
    }


def save_images(images, archive):
    """Keep exact application images in the local task, outside the agent build context."""
    tags = {}
    for ref, meta in images.items():
        if ref.startswith("sha256:") or "@" in ref:
            # Never save unrelated local aliases (or restore over a user's latest tag).
            tag = "rex-replay:input-" + meta["id"].removeprefix("sha256:")
            subprocess.run(["docker", "tag", meta["id"], tag], check=True)
        else:
            tag = ref
        tags[tag] = meta["id"]
    subprocess.run(["docker", "image", "save", "-o", str(archive), *tags], check=True)
    return {"sha256": digest(archive), "tags": tags}


def poster_pack(repo, folder):
    """Keep the pinned poster and just enough Git objects to read it by revision."""
    revision, path = POSTER.split(":")
    cmd = ["git", "-C", str(repo)]
    names = [revision, revision + "^{tree}"]
    names += [
        revision + ":" + str(parent)
        for parent in Path(path).parents
        if str(parent) != "."
    ]
    objects = subprocess.check_output([*cmd, "rev-parse", *names, POSTER])
    data = subprocess.check_output([*cmd, "pack-objects", "--stdout"], input=objects)
    (folder / "ocr/poster.pack").write_bytes(data)


def snapshot(source, folder, review_repo):
    """Take only the original fixtures, startup code and lead opening. Omit job logs."""
    config = json.loads((source / "service/operator.json").read_text())
    original = Path(config.pop("inputs"))
    reviewed = Path(config.pop("map"))
    if digest(reviewed) != config["map_sha256"]:
        raise ValueError("Unexpected workflow map")
    replay = json.loads(reviewed.read_text())["replay"]
    # The remaining map contains builder-only evaluation evidence.
    opening = {key: replay[key] for key in ("work_repo", "initial_checkout", "opening")}
    opening["saves"] = [{"id": row["id"]} for row in replay["saves"]]
    write(folder / "runtime-map.json", {"replay": opening})
    config["map_sha256"] = digest(folder / "runtime-map.json")
    manifest = folder / "inputs/manifest.json"
    copy(original / "manifest.json", manifest, config["manifest"])
    for name, expected in json.loads(manifest.read_text())["files"].items():
        if not name or Path(name).name != name or name in ("..", "manifest.json"):
            raise ValueError("Invalid capture path")
        copy(original / name, manifest.parent / name, expected)
    for name in INSTALL["FILES"]:
        copy(source / name, folder / name)
    for name in INSTALL["CHANGES"]:
        copy(INSTALL["OVERLAY"] / name, folder / name)
    # No complete reviewer checkout, remotes or login files.
    config.pop("ocr_source", None)
    poster_pack(review_repo, folder)
    write(folder / "service/operator.json", config)
    copy(HERE / "Containerfile", folder / "Containerfile")
    return config


def export(source, review_repo):
    """Write a fresh, relocatable capture with a separately reviewable integrity index."""
    if any((ASSETS / name).exists() for name in ("data", "setup", "images")):
        raise FileExistsError("Use a clean staging directory for a new capture")
    with tempfile.TemporaryDirectory(dir=ASSETS) as tmp:
        folder = Path(tmp) / "seed"
        folder.mkdir()
        config = snapshot(source, folder, review_repo)
        state = json.loads((folder / "inputs/initial-state.json").read_text())
        images = record_images(config, state)
        lock = {
            "version": 1,
            "opening": state["base_sha"],
            "database": "migrate opening, dump, restore into replay",
            "images": images,
            "archive": save_images(images, Path(tmp) / "images.tar"),
            "files": {
                p.relative_to(folder).as_posix(): digest(p)
                for p in sorted(folder.rglob("*"))
                if p.is_file()
            },
        }
        write(Path(tmp) / "manifest.json", lock)
        publish(Path(tmp), lock)


def publish(root, lock):
    """Keep starting data separate from setup code and the large image archive."""
    paths = {name: INSTALL["member"](name) for name in lock["files"]}
    if len(set(paths.values())) != len(paths):
        raise ValueError("Duplicate replay paths")
    for name, path in paths.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        (root / "seed" / name).rename(target)
    (root / "images").mkdir()
    (root / "images.tar").rename(root / "images/replay.tar")
    for name in ("data", "setup", "images"):
        (root / name).rename(ASSETS / name)
    (root / "manifest.json").replace(ASSETS / "replay.json")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    os.umask(0o077)
    parser.add_argument("--review-repo", required=True, type=Path)
    args = parser.parse_args()
    export(args.capture.resolve(strict=True), args.review_repo.resolve(strict=True))
