"""Build the native Rex lane and the shared application services from this task."""

import argparse
import json
import hashlib
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

TASK = Path(__file__).resolve().parent
ENV = TASK / "environment"


def lane_context(dest):
    """Reproduce the plugin's lane build without Git, local overlays or user logins."""
    plugin = ENV / "plugin"
    sandbox = plugin / "docker-sandbox-environments"
    for name in ("home", "bin", "etc"):
        shutil.copytree(sandbox / name, dest / name)
    # A private archive can be extracted with umask 077. Docker installs these
    # public settings as root, while every Codex process runs as the lane user.
    codex = dest / "etc/codex"
    codex.chmod(0o755)
    (codex / "config.toml").chmod(0o644)
    for name in ("lane.json", "sandbox.md", "check", "sync/carry-in.sql"):
        shutil.copy2(sandbox / name, dest)
    shutil.copytree(
        plugin,
        dest / "plugin",
        ignore=shutil.ignore_patterns("docker-sandbox-environments"),
    )
    (dest / "plugins").mkdir()
    # The lane prepares the opening checkout's tools while the image is built. It keeps none of these files.
    (dest / "opening").mkdir()
    state = ENV / "initial_state"
    for path in [*state.glob("history.pack.0*"), state / "shallow", TASK / "vendor/harbor-uv-cache.tgz"]:
        shutil.copyfile(path, dest / "opening" / path.name)
    pulls = json.loads((state / "initial-state.json").read_text())["open_pulls"]
    commits = [json.loads((state / "manifest.json").read_text())["initial_checkout"], *(pull["sha"] for pull in pulls)]
    (dest / "opening/commits").write_text("\n".join(commits) + "\n")
    # Keep the recorded plugin byte-identical. Only adapt the temporary recipe.
    recipe = (sandbox / "lane.dockerfile").read_text()
    base = "docker.io/sbx/shell-image:latest"
    install = "RUN curl -fsSL https://chatgpt.com/codex/install.sh"
    if recipe.count(base) != 1 or recipe.count(install) != 1:
        raise ValueError("Unexpected frozen lane recipe")
    recipe = recipe.replace(
        base,
        "docker.io/sbx/shell-image@sha256:5fa1ca4b5bfef64cb4abe0b3629a79003da4e69d66f2f585c55483cb6de37ada",
    )
    # Ubuntu tar fails with ENOSYS under amd64 emulation during CLI extraction.
    tar = "COPY --from=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 /bin/tar /usr/local/bin/tar"
    # seat-proxy reads its Pi defaults relative to its installed bin directory.
    settings = "home/.pi/agent/settings.json"
    target = "FROM lane AS check"
    if recipe.count(target) != 1:
        raise ValueError("Cannot locate the end of the native lane build")
    recipe = recipe.replace(
        target,
        f"COPY --chown=agent:agent {settings} /home/agent/.local/{settings}\n{target}",
    )
    (dest / "lane.dockerfile").write_text(recipe.replace(install, tar + "\n" + install))


def verify_dependencies(services):
    """Refuse incomplete application packs before Docker builds either image."""
    lockfile = services / "api-lock.json"
    if services.parent.is_symlink() or services.is_symlink() or lockfile.is_symlink():
        raise ValueError("Refusing linked service inputs")
    lock = json.loads(lockfile.read_text())
    for key, name in [
        ("harbor", "harbor.tar.gz"),
        ("requirements", "api.txt"),
        ("ocr", "ocr.tar.gz"),
    ]:
        file = services / name
        if (
            file.is_symlink()
            or not file.is_file()
            or hashlib.sha256(file.read_bytes()).hexdigest() != lock[key]
        ):
            raise ValueError(
                f"Missing or changed {name}. Use the populated rehearsal archive."
            )


def engine_platform():
    """The chip Docker runs on. Building for another one emulates it, and some system calls then fail."""
    version = ["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"]
    return subprocess.check_output(version, text=True).strip()


def build(platform, prefix, cold):
    """Only send build inputs to Docker. Never include trial data or grading files."""
    runpy.run_path(str(TASK / "stage_plugin.py"))["stage"](TASK)
    verify_dependencies(ENV / "services")
    # These images never leave the machine, so compressing them only costs time: exporting the
    # lane took 7 minutes of a 20-minute setup on 28 December.
    output = "type=image,compression=uncompressed,unpack=true"
    cmd = ["docker", "build", "--platform", platform, "--output", output]
    if cold:
        cmd.extend(["--no-cache", "--pull"])
    history = {
        "HISTORY_REPOSITORY": json.loads((ENV / "sources.json").read_text())["repository"],
        "HISTORY_COMMIT": json.loads(
            (ENV / "initial_state/initial-state.json").read_text()
        )["base_sha"],
    }
    inputs = [f"--build-arg={name}={value}" for name, value in history.items()]
    subprocess.run(
        [*cmd, *inputs, "-t", prefix + ":services", str(ENV / "services")], check=True
    )
    with tempfile.TemporaryDirectory() as tmp:
        lane_context(Path(tmp))
        subprocess.run(
            [
                *cmd,
                "-t",
                prefix + ":lane",
                "--target",
                "lane",
                "-f",
                str(Path(tmp) / "lane.dockerfile"),
                tmp,
            ],
            check=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--platform",
        choices=["linux/amd64", "linux/arm64"],
        help="Defaults to the chip Docker runs on.",
    )
    parser.add_argument("--prefix", default="rex-rehearsal")
    parser.add_argument(
        "--cold",
        action="store_true",
        help="Rebuild every step and check base images against the registry.",
    )
    args = parser.parse_args()
    build(args.platform or engine_platform(), args.prefix, args.cold)
