"""Read-only checks of the staged replay. Starts no containers or agents."""

from pathlib import Path
import json
import runpy
import subprocess


def images(config, state):
    """Docker inputs used by the replay and verifier."""
    dockerfile = Path(__file__).resolve().parents[1] / "task/tests/Dockerfile"
    return [
        config["image"],
        config["ci"]["image"],
        config["ci"]["database"],
        "tts-gym:app-" + state["base_sha"],
        "tts-gym:app-" + config["advance"]["tip"],
        "tts-gym:review",
        "tts-gym:lane",
        "tts-reuse:forge",
        "tts-reuse:pome",
        "tts-gym:runtime",
        "tts-gym:build-tools",
        "lane:latest",
        next(line.split()[1] for line in dockerfile.read_text().splitlines() if line.startswith("FROM ")),
        "sha256:6a61f3ebaed5f315cec908d140fc2837d2f81ff8bacd006cbbcb9ad7285ed1fa",
    ]


def check(directory):
    """Check the repaired host code separately from the captured world and Docker images."""
    here = Path(__file__).resolve().parent
    package = runpy.run_path(str(here / "install.py"))
    digest = package["digest"]
    root = directory.parent
    if (
        not directory.is_absolute()
        or directory.is_symlink()
        or directory.name != "service"
    ):
        raise ValueError(
            "Pass the absolute service directory of a trusted installation"
        )
    for filename in package["FILES"] + package["CHANGES"]:
        path = root / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or linked operator input: {filename}")
        if filename in package["CHANGES"] and digest(path) != digest(
            here / "overlay" / filename
        ):
            raise ValueError(f"Installed repair differs: {filename}")
        if path.suffix == ".py":
            compile(path.read_bytes(), filename, "exec")
        elif path.suffix == ".sh":
            subprocess.run(["bash", "-n", str(path)], check=True)
    if (root / "live").resolve() != directory.resolve():
        raise ValueError("Unexpected service alias")
    config = json.loads((directory / "operator.json").read_text())
    if config.get("checkout_recipe") != digest(here / "Containerfile"):
        raise ValueError("Reinstall the operator for the current checkout recipe")
    launch = runpy.run_path(str(here.parent / "run_team.py"))
    for path, expected in [
        (directory / "contract.md", launch["SERVICE_CONTRACT"]),
        (directory / "prior-job.json", config["prior_job"]),
        (directory / "advance.pack", config["advance"]["sha256"]),
        (root / "runtime-map.json", config["map_sha256"]),
    ]:
        if digest(path) != expected:
            raise ValueError(f"Digest mismatch: {path.name}")
    if (
        Path(config["map"]) != root / "runtime-map.json"
        or Path(config["inputs"]) != root / "inputs"
    ):
        raise ValueError("Expected a self-contained capture")
    state = runpy.run_path(str(directory / "stage.py"))["validate"](
        root / "inputs", config["manifest"]
    )
    if state["base_sha"] != config["advance"]["base"]:
        raise ValueError("Independent change has the wrong base")
    repo = config.get(
        "ocr_source", str(Path.home() / "Projects/agentic-tooling/open-code-review")
    )
    poster = subprocess.check_output(
        [
            "git",
            "-C",
            repo,
            "show",
            "bc7b189da8dd3455a2780302840c22cdd474332b:scripts/github-actions/post-review-comments.js",
        ]
    )
    if (
        package["sha256"](poster).hexdigest()
        != "aa145139b8c1d574290b1377d2631f1a03c48a5d5304a95332103b01f475f6cf"
    ):
        raise ValueError("Unexpected OCR poster")
    print("Operator code, manifest, fixture hashes, prior job and map match.")
    references = images(config, state)
    subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", *references],
        stdout=subprocess.DEVNULL,
        check=True,
    )
    print(
        f"{len(references)} local Docker image references found. No team or model calls started."
    )


def selected():
    """Resolve the same installation as the launcher."""
    launch = runpy.run_path(str(Path(__file__).resolve().parent.parent / "run_team.py"))
    return launch["service_directory"]()


if __name__ == "__main__":
    check(selected())
