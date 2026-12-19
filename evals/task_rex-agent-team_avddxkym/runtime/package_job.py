"""Export a private Harbor job ZIP and the smaller, pre-verdict archive for replay."""

import argparse
import os
from pathlib import Path
from runpy import run_path
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent


def export(trial, destination):
    """Reuse Harbor's collected tar, or assemble it from a legacy four-packet job."""
    job = trial.parent
    if not (job / "result.json").is_file() or not (trial / "result.json").is_file():
        raise ValueError("Select one finished Harbor trial directory")
    if destination.is_relative_to(job):
        raise ValueError("Write the archive outside the job")
    paths = sorted(job.rglob("*"))
    if any(path.is_symlink() for path in paths):
        raise ValueError("Linked file in job")
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    archive = destination / "rex_final.tar.gz"
    saved = trial / "artifacts/tmp/rex_final.tar.gz"
    if saved.is_file():
        shutil.copyfile(saved, archive)
    else:
        stage = run_path(str(HERE / "overlay/service/operations.py"))["stage_evidence"]
        package = run_path(str(HERE.parent / "task/environment/grading/collect.py"))[
            "package"
        ]
        with TemporaryDirectory() as temp:
            stage(trial / "agent", trial / "native", Path(temp))
            package(trial / "artifacts/logs/artifacts", Path(temp), archive)
    zip_path = destination / (job.name + ".zip")
    with ZipFile(zip_path, "x", ZIP_DEFLATED) as target:
        for path in paths:
            if path.is_symlink():
                raise ValueError("Linked file in job")
            if path.is_file():
                target.write(path, path.relative_to(job.parent))
        if not saved.is_file():
            target.write(archive, "replay/" + trial.name + "/rex_final.tar.gz")
    print(zip_path)
    print(archive)


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trial", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    export(args.trial.resolve(), args.destination.resolve())
