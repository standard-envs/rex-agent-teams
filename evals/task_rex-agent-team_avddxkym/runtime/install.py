"""Stage trusted Rex services and private replay assets outside the task.

Run explicitly after inspecting the host code. Never import a service from a
participant workspace or copy credentials, previous trial output or a live DB.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import secrets
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
OVERLAY = HERE / "overlay"

# Pin the file list, since the source can also hold live logs and credentials.
FILES = """
Dockerfile actions.py advance-backend.sh boot.sh close.sh local-review.py
next-pr.py release_service.py review-worker.sh runner-local.py
more.tar web-cache.tar toolkit/toolkit.tar prior.git/shallow prior.pack
history/deploy.json history/excerpts.json history/excerpts.py history/jobs.json
history/release.json history/restore.py history/snapshot.json
ocr/bot.py ocr/gym.yaml ocr/post.mjs ocr/relay.py ocr/renew.py ocr/review.py
ocr/run-review.sh ocr/submit.mjs
service/advance.pack service/advance.py service/attachment.py service/checks.sh
service/client_health.py service/configure.py service/contract.md service/forge.sh
service/issue.py service/lane_checks.py service/linear.mjs service/lineup.py
service/mcp-probe.py service/mutations.py service/native-setup.sh service/prior-job.json
service/prior_job.py service/pull_request.py service/queries.py service/record-push.py
service/refresh.py service/replay-sequence.yaml service/repository.py service/review_comments.py
service/review_thread.py service/routes.py service/run_logs.py service/snapshot.py
service/stage.py service/start-mcp.sh service/tts_services.py
""".split()
CHANGES = """
backend.sh delivery.py ship.py service/checkout.sh archive_refs.py observe.py peer.py probe-watch.py probes.py ocr/dispatch.py ocr/start.py
service/ci.py service/evidence.py service/launch.py service/offline-tools.sh
service/operations.py service/provision.sh service/receipts.py service/review_evidence.py
service/seat_traces.py service/tts_comment.py
""".split()


def member(name):
    """Map an installed service path to a relative Harbor build input."""
    path = Path(name)
    if (
        not name
        or path.is_absolute()
        or ".." in path.parts
        or path.as_posix() != name
        or name == "."
    ):
        raise ValueError("Invalid replay path")
    if path.parts[0] == "inputs":
        return Path("data") / path.relative_to("inputs")
    if path.suffix in {".json", ".pack", ".tar"} or name == "prior.git/shallow":
        return Path("data") / path
    return Path("setup") / path


def digest(path):
    """Hash a file without loading a Git pack or package cache into memory."""
    h = sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def copy(src, dst, expected=None):
    """Only copy regular files. Docker copies preserve mode for non-root readers."""
    if src.is_symlink() or not src.is_file():
        raise ValueError(f"Missing or linked input {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    if expected is not None and digest(dst) != expected:
        raise ValueError(f"Unexpected digest for {src.name}")
    dst.chmod(
        0o755
        if src.suffix == ".sh"
        else 0o644
        if src.suffix in {".py", ".mjs"}
        else 0o600
    )


def checkout_label(original, recipe):
    """Bind Docker's build record to the immutable base ID and checkout recipe."""
    return "org.rex.gym.checkout=" + sha256((original + recipe).encode()).hexdigest()


def prepare_image(config, *, rebuild=False):
    """Build a local dependency layer once, with no baked-in participant checkout."""
    original = config.get("toolchain_image", config["image"])
    if not re.fullmatch("sha256:[0-9a-f]{64}", original):
        raise ValueError("Expected a local immutable toolchain image ID")
    recipe = HERE / "Containerfile"
    tag = "tts-gym:empty-" + sha256((original + digest(recipe)).encode()).hexdigest()
    # An existing installation may be using a prior build with the same inputs.
    tag += "-" + secrets.token_hex(6)
    # Dockerfile FROM takes a local image reference. Resolve it from the approved ID.
    source = "tts-gym:source-" + original.split(":")[1]
    subprocess.run(["docker", "tag", original, source], check=True)
    subprocess.run(
        [
            "docker",
            "build",
            *(["--no-cache"] if rebuild else []),
            "--label",
            checkout_label(original, digest(recipe)),
            "--network=none",
            "--pull=false",
            "--build-arg",
            "TOOLCHAIN=" + source,
            "-t",
            tag,
            "-",
        ],
        input=recipe.read_bytes(),
        check=True,
    )
    image = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", tag], text=True
    ).strip()
    config.update(toolchain_image=original, image=image, checkout_recipe=digest(recipe))


def install(source, dest, prepare=prepare_image):
    """Publish a fresh private copy only after validating the captured inputs."""
    source = source.resolve(strict=True)
    dest = dest.absolute()
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(
            f"Choose a new operator directory. Already exists: {dest}"
        )
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    config = json.loads((source / "service/operator.json").read_text())
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp) / "operator"
        for name in FILES:
            copy(source / name, root / name)
        for name in CHANGES:
            copy(OVERLAY / name, root / name)
        service = root / "service"
        for name, expected in [
            ("prior-job.json", config["prior_job"]),
            ("advance.pack", config["advance"]["sha256"]),
        ]:
            if digest(service / name) != expected:
                raise ValueError(f"Wrong replay input {name}")
        original = Path(config["inputs"])
        manifest = root / "inputs/manifest.json"
        copy(original / "manifest.json", manifest, config["manifest"])
        for name, expected in json.loads(manifest.read_text())["files"].items():
            if (
                not name
                or name in (".", "..", "manifest.json")
                or Path(name).name != name
            ):
                raise ValueError("Unexpected manifest path")
            copy(original / name, root / "inputs" / name, expected)
        copy(Path(config["map"]), root / "runtime-map.json", config["map_sha256"])
        config.update(inputs=str(dest / "inputs"), map=str(dest / "runtime-map.json"))
        prepare(config)
        (service / "operator.json").write_text(json.dumps(config, indent=2) + "\n")
        (root / "live").symlink_to("service", target_is_directory=True)
        root.chmod(0o700)
        root.rename(dest)
    return dest / "service"


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        type=Path,
        help="trusted operator root containing service/operator.json",
    )
    parser.add_argument(
        "destination", type=Path, help="new private operator root outside the checkout"
    )
    args = parser.parse_args()
    print(install(args.source, args.destination))
