"""Recompute objective checks from sealed Git objects in isolated worker containers.

No launch, agent, forge, board, or authenticated event is reconstructed. Mount the
output as a verifier-only input. Never read probe supplements from candidate files.
"""

import argparse
import json
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
TESTS = HERE.parent / "tests"
obs = runpy.run_path(str(TESTS / "observations.py"))
probes = runpy.run_path(str(HERE / "probes.py"))


def run(archive, output, image):
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw, packets = root / "raw", root / "packets"
        runpy.run_path(str(TESTS / "restore.py"))["restore"](archive, packets, raw)
        audit = obs["Audit"](raw, packets)
        obs["load_objects"](root / "base", audit.initial / "history.pack")
        repo = root / "forge"
        obs["load_objects"](repo, audit.final / "forge.bundle", bundle=True)
        (repo / "shallow").write_bytes((audit.initial / "shallow").read_bytes())
        watcher = SimpleNamespace(forge=None, disk=repo, image=image)
        results = []
        for ticket, branch in audit.active().items():
            pr = next((p for p, spec in obs["PULLS"].items() if spec[0] == ticket), None)
            trial = audit.trial
            row = (
                trial.snapshot(pr)
                if pr
                else obs["scorer"]["latest"](trial.rows("peer/branch", ticket=ticket, kind="final"))
            )
            if not row or not all(obs["sha"](row.get(k)) for k in ("base", "head")):
                raise ValueError("Missing checkout for " + ticket)
            for group in ("project", *probes["GROUPS"][ticket]):
                print(ticket, group, row["head"], flush=True)
                dest = output / (ticket + "-" + group)
                with dest.with_suffix(".log").open("wb") as log:
                    cases = probes["run_group"](watcher, dict(row, ticket=ticket), group, log)
                dest.with_suffix(".json").write_text(json.dumps(cases))
                results.extend(cases)
        data = dict(run_id=audit.run, image=image, cases=results)
        (output / "checks.json").write_text(json.dumps(data, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--image",
        required=True,
        help="Local trial service image, with PostgreSQL and the application toolchain",
    )
    args = parser.parse_args()
    run(args.archive, args.output, args.image)
