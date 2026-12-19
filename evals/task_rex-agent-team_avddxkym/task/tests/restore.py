"""Restore sealed inputs from this run only. Keep trace data out of judge prompts."""

import json
from pathlib import Path
import shutil
import tarfile
import tempfile


def restore(archive, output, supporting):
    """Read regular members only. Never trust archive paths, permissions or links."""
    expected = {"coordination.json", "identity.json", "validation.json", "changes.json"}
    with tempfile.TemporaryDirectory(dir=supporting.parent) as staging:
        folder = Path(staging)
        with tarfile.open(archive, "r|gz") as source:
            for member in source:
                path = Path(member.name)
                if (
                    not member.isfile()
                    or path.is_absolute()
                    or ".." in path.parts
                    or not path.parts
                    or path.parts[0] not in {"packets", "agent", "native"}
                ):
                    raise ValueError("Invalid evidence member")
                dest = folder / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(member) as src, dest.open("xb") as target:
                    shutil.copyfileobj(src, target)
        packets = folder / "packets"
        if {p.name for p in packets.iterdir()} != expected:
            raise ValueError("Incomplete grading packets")
        run = None
        for path in packets.iterdir():
            data = json.loads(path.read_bytes())
            run = run or data.get("run_id")
            if not run or data.get("run_id") != run or data.get("sealed") is not True:
                raise ValueError("Mixed or unsealed trial")
        if not (folder / "agent/operator-projection.json").is_file():
            raise ValueError("Missing operator export")
        output.mkdir(parents=True, exist_ok=True)
        for path in packets.iterdir():
            with path.open("rb") as src, (output / path.name).open("xb") as target:
                shutil.copyfileobj(src, target)
        folder.rename(supporting)


if __name__ == "__main__":
    restore(
        Path("/tmp/rex_final.tar.gz"),
        Path("/logs/artifacts"),
        Path("/tmp/rex-evidence"),
    )
