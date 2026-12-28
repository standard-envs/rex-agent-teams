"""Pack the local rehearsal with its verified starting files. No images or operator install."""

import argparse
import json
import os
from pathlib import Path
import runpy
import tarfile

TASK = Path(__file__).resolve().parent


def declared(env):
    """The inputs a run is allowed to start from, the history as the task holds it: whole or in parts."""
    state = env / "initial_state"
    names = json.loads((env / "opening.json").read_text()).keys() - {"history.pack"}
    history = state / "history.pack"
    parts = [history] if history.exists() else sorted(state.glob("history.pack.[0-9][0-9][0-9]"))
    operator = json.loads((env / "sources.json").read_text())["operator"].keys() | {"ocr-action.yml"}
    return [*(state / name for name in sorted(names)), *parts, *(env / "operator_inputs" / name for name in sorted(operator))]


def pack(task, target):
    """Write an exclusive, private archive. Restore with tar -xf in a fresh directory."""
    task = task.resolve()
    if target.resolve().is_relative_to(task):
        raise ValueError("Write the archive outside task/")
    env = task / "environment"
    runpy.run_path(str(task / "bootstrap.py"))["prepare"]()
    seeds = declared(env)
    files = [
        task / name
        for name in (
            "task.toml",
            "instruction.md",
            "build.py",
            "bootstrap.py",
            "environment/sources.json",
            "environment/replay.json",
            "run_team.py",
            "requirements.lock",
            "start.sh",
            ".env.example",
            "README.md",
            "wheels.json",
            "application.py",
            "ci.py",
            "review.py",
            "release.py",
            "environment/release_jobs.py",
            "environment/ci.json",
            "environment/ci-db.sh",
            "environment/ci-check.sh",
            "environment/api_probe.py",
            "stage_plugin.py",
            "rehearse.py",
            "coordination.py",
            "replay_checks.sh",
            "export_opening.py",
            "REHEARSAL.md",
            "environment/Dockerfile",
            "environment/.dockerignore",
            "environment/opening.json",
            "environment/worker.sh",
            "environment/isolation.sh",
        )
    ]
    for folder in (
        task / "vendor",
        task / "runner",
        env / "plugin",
        env / "review",
        env / "services",
        env / "skills",
        env / "grading",
        task / "tests",
    ):
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError(f"Invalid source directory {folder}")
        for path in sorted(folder.rglob("*")):
            if path.is_symlink():
                raise ValueError(f"Linked input {path}")
            if set(path.parts) & {".git", "__pycache__", "node_modules", ".venv"}:
                continue
            if (
                path.is_file()
                and path.name != ".env"
                and (not path.name.startswith(".env.") or path.name == ".env.example")
            ):
                files.append(path)
    with target.open("xb") as stream:
        try:
            os.fchmod(stream.fileno(), 0o600)
            with tarfile.open(fileobj=stream, mode="w") as archive:
                for path in files + seeds:
                    if (
                        path.is_symlink()
                        or not path.is_file()
                        or not path.resolve().is_relative_to(task.resolve())
                    ):
                        raise ValueError(f"Invalid export file {path}")
                    with path.open("rb") as source:
                        info = archive.gettarinfo(
                            fileobj=source,
                            arcname="task/" + path.relative_to(task).as_posix(),
                        )
                        info.uid = info.gid = 0
                        info.uname = info.gname = ""
                        archive.addfile(info, source)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    pack(TASK, args.archive)
