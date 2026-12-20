"""Pack the local rehearsal with its verified starting files. No images or operator install."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import tarfile

TASK = Path(__file__).resolve().parent


def pack(task, target):
    """Write an exclusive, private archive. Restore with tar -xf in a fresh directory."""
    if target.resolve().is_relative_to(task.resolve()):
        raise ValueError("Write the archive outside task/")
    env = task / "environment"
    seeds = runpy.run_path(str(TASK / "rehearse.py"))["validate"](env)
    runpy.run_path(str(TASK / "build.py"))["verify_dependencies"](env / "services")
    action = env / "operator_inputs/ocr-action.yml"
    lock = json.loads((env / "services/api-lock.json").read_bytes())
    if (
        action.parent.is_symlink()
        or action.is_symlink()
        or not action.is_file()
        or hashlib.sha256(action.read_bytes()).hexdigest() != lock["ocr_action"]
    ):
        raise ValueError("Missing or changed OCR action metadata")
    files = [
        task / name
        for name in (
            "task.toml",
            "instruction.md",
            "build.py",
            "bootstrap.py",
            "environment/sources.json",
            "environment/operator_inputs/ocr-action.yml",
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
