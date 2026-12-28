"""Restore sealed inputs from this run only. Keep trace data out of judge prompts."""

import hashlib
import json
import shutil
import tarfile
import tempfile
from pathlib import Path
from runpy import run_path


def check_state(root, run):
    """Verify both snapshots before any rubric can consume the trial."""
    for phase in ("initial", "final"):
        folder = root / phase
        manifest = json.loads((folder / "manifest.json").read_bytes())
        if manifest.get("phase") != phase or manifest.get("run_id") != run:
            raise ValueError("Mismatched world snapshot")
        required = {
            "tracker.json",
            "forge.json",
            "application.dump",
            "lane.refs",
            "forge.refs",
            "lane-edits.tar",
            "ledger.dump",
        }
        if phase == "initial":
            required.update({"history.pack", "shallow", "initial-state.json"})
        supplied = manifest["sha256"]
        if not required.issubset(supplied) or set(supplied) != {
            p.name for p in folder.iterdir() if p.name != "manifest.json"
        }:
            raise ValueError("Incomplete world snapshot")
        for name, expected in supplied.items():
            with (folder / name).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError("World snapshot checksum mismatch")


def restore(archive, output, supporting):
    """Read regular members only. Never trust archive paths, permissions or links."""
    expected = {"coordination.json", "identity.json", "validation.json", "changes.json"}
    with tempfile.TemporaryDirectory(dir=supporting.parent) as staging:
        folder = Path(staging)
        # Charge expanded bytes, including a second copy of the scoring packets.
        # Respect this verifier's available space, even for a sparse archive.
        budget = shutil.disk_usage(folder).free
        reserved = 0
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
                if path.parts[0] == "packets":
                    reserved += member.size
                budget = min(budget, shutil.disk_usage(folder).free)
                if member.size < 0 or member.size + reserved >= budget:
                    raise ValueError("Insufficient verifier space for evidence")
                budget -= member.size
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
        projection = json.loads(
            (folder / "agent/operator-projection.json").read_bytes()
        )
        ids = {row.get("run_id") for rows in projection.values() for row in rows}
        if len(ids) != 1:
            raise ValueError("Missing or mixed operator identity")
        private = ids.pop()
        if (
            not isinstance(private, str)
            or not private
            or run
            not in (private, "run-" + hashlib.sha256(private.encode()).hexdigest())
        ):
            raise ValueError("Operator export is from a different trial")
        state = folder / "native/state"
        # Packet-only archives predate snapshots and remain replayable.
        identity = json.loads((packets / "identity.json").read_bytes())
        validation = json.loads((packets / "validation.json").read_bytes())
        # Only the verifier can supply this derived field. Keep the sealed originals
        # intact in supporting/packets, including for packet-only legacy replays.
        rewrite = "forge_readback" in validation or "ownership_readback" in validation
        validation.pop("ownership_readback", None)
        validation.pop("forge_readback", None)
        if state.exists() or identity.get("world_snapshot"):
            check_state(state, private)
            try:
                snapshots = [json.loads((state / phase / "forge.json").read_bytes())
                             for phase in ("initial", "final")]
            except ValueError:
                snapshots = []
            if snapshots:
                trial = run_path(str(Path(__file__).with_name("score.py")))["Trial"](packets)
                ownership = trial.observed_ownership(folder / "agent")
                if ownership:
                    validation["ownership_readback"] = ownership
                    rewrite = True
                recovered = trial.readback(*snapshots)
                if recovered:
                    validation["forge_readback"] = recovered
                    rewrite = True
        output.mkdir(parents=True, exist_ok=True)
        for path in packets.iterdir():
            with path.open("rb") as src, (output / path.name).open("xb") as target:
                if path.name == "validation.json" and rewrite:
                    target.write(json.dumps(validation).encode())
                else:
                    shutil.copyfileobj(src, target)
        folder.rename(supporting)


if __name__ == "__main__":
    restore(
        Path("/tmp/rex_final.tar.gz"),
        Path("/logs/artifacts"),
        Path("/tmp/rex-evidence"),
    )
