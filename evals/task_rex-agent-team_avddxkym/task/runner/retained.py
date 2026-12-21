"""Read limited corroboration from the same retained Harbor trial.

The board end marker and installed job are persistent records. Never treat a
post-run process list or working tree as a snapshot at the moment of exit.
"""

from pathlib import Path
import json
import re
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
world = runpy.run_path(str(HERE / "world_archive.py"))
instant = runpy.run_path(str(HERE.parent / "tests/score.py"))["instant"]


def records(folder):
    manifest = json.loads((folder / "native/state/final/manifest.json").read_bytes())
    run = manifest["run_id"]
    result = json.loads((folder / "result.json").read_bytes())
    name = result["trial_name"]
    prefix = name.lower().replace("__", "-")
    if folder.name != name or not re.fullmatch(re.escape(prefix) + r"-env-[a-z0-9]+", run):
        raise ValueError("Harbor trial identity differs from the retained world")
    execution = result["agent_execution"]
    lane = result["agent_result"]["metadata"]["native_lane"]
    if lane.get("missing_board_tables") or lane.get("session_gaps"):
        raise ValueError("Harbor recorded incomplete native evidence")

    def read(suffix, *args):
        return subprocess.check_output(
            ["docker", "exec", "th_" + run + "_lane" + suffix, *args], text=True
        )

    # A refused board end leaves no marker. Other read or Docker errors must surface.
    ended = read("", "python3", "-I", "-c", world["END_MARKER"] + "import sys; print(end_marker(sys.argv[1]))",
                 "/home/agent/runs/probe/ended").strip()
    gateway = json.loads(read("-forge", "python", "-I", "-c", world["GATE"]))
    return dict(
        run_id=run,
        gateway=gateway,
        supervisor=dict(
            started=instant(execution["started_at"]),
            finished=instant(execution["finished_at"]),
            done=lane["done"],
            ended=instant(ended) if ended else None,
        ),
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    data = records(args.trial.resolve())
    with args.destination.open("x") as stream:
        json.dump(data, stream)
