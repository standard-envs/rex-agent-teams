"""Materialize the operator's roster, with any CLI/model/effort picks, for the installed Rex lineup."""

import json
import os
from pathlib import Path
import re
import shutil
import sys


def program(cli):
    """One program can have two names: know a CLI by the file it starts."""
    return os.path.realpath(shutil.which(cli) or cli)


def pick(roster, picks):
    """Give each agent of the roster the CLI, model and effort the task names for it.

    Accepts either `{seat: {"cli": ..., "model": ..., "reasoning": ...}}` or legacy `{seat: "model"}`.
    Returns `{seat: {"cli": ..., "model": ...}}` for each changed seat.
    """
    seats = [
        (
            str(roster["orchestrator"].get("name") or "").strip() or "orchestrator",
            roster["orchestrator"],
        ),
        *[
            (str(s.get("name") or "").strip() or f"agent{i}", s)
            for i, s in enumerate(roster["seats"], 1)
        ],
    ]
    starts = {program(s["cli"]): dict(s) for _, s in reversed(seats)}
    started = {}
    for name, seat in seats:
        raw = picks.get(name)
        if not raw:
            continue
        if isinstance(raw, str):
            cli = seat["cli"]
            model = raw
            effort = ""
        else:
            cli = raw.get("cli") or seat["cli"]
            model = raw.get("model") or ""
            effort = raw.get("reasoning") or ""
        own = seat.get("reasoning") or ""
        eff_existing = seat["model"].replace("{reasoning}", own)
        if not model:
            model = eff_existing
        eff_pick = model.replace("{reasoning}", effort) if effort else model
        same = (cli, eff_pick) == (seat["cli"], eff_existing)
        if same and effort in ("", own):
            continue
        row = (starts | {program(seat["cli"]): seat}).get(program(cli))
        if not row:
            sys.exit(f"{name}: this lane has no start command for {cli}")
        command = row["command"]
        # The effort goes where this CLI's own row has it: in the model's name or in an option.
        if effort and "{reasoning}" in row["model"]:
            # There the picked level takes the place of any the name already ends in.
            model = (
                re.sub(r"-(?:\{reasoning\}|low|medium|high|xhigh|max)$", "", model)
                + "-{reasoning}"
            )
        elif not effort:
            command = re.sub(
                r" -\S+[ =]('[^']*\{reasoning\}[^']*'|\S*\{reasoning\}\S*)", "", command
            )
        provider = re.search(r"(\S+/)\{model\}", command)
        if provider and model.startswith(provider[1]):
            command = command.replace(provider[0], "{model}")
        seat.update(cli=row["cli"], model=model, reasoning=effort, command=command)
        started[name] = {
            "cli": row["cli"],
            "model": model.replace("{reasoning}", effort),
        }
    return started


def label(roster, group, changed):
    """Name each changed agent after the model it now runs, so the lineup's rungs still hold.

    A second agent on one model gets a number and that model's rungs. A model the lineup has
    no name for keeps its agent's own."""
    seats = {
        str(seat.get("name") or "").strip() or f"agent{i}": seat
        for i, seat in enumerate(roster["seats"], 1)
    }
    known = sorted((s["model_window"] for s in seats.values()), key=len, reverse=True)
    runs = {
        name: next((k for k in known if k in seats[name]["model"]), None)
        for name in changed
        if name in seats
    }
    before = {seat["model_window"] for seat in seats.values()}
    taken = {seat["model_window"] for name, seat in seats.items() if not runs.get(name)}
    for name, family in runs.items():
        if not family:
            continue
        window, number = family, 1
        while window in taken:
            number += 1
            window = f"{family}{number}"
        taken.add(window)
        seats[name]["model_window"] = window
        for rung in group.get("rungs", {}).values():
            if family in rung and window not in rung:
                rung.append(window)
    gone = before - {seat["model_window"] for seat in seats.values()}
    for rung in group.get("rungs", {}).values():
        rung[:] = [window for window in rung if window not in gone]


if __name__ == "__main__":
    p = (
        Path("/opt/lane/plugin/lineups")
        if Path("/opt/lane/plugin/lineups").is_dir()
        else Path("/opt/plugin/lineups")
    )
    group = json.loads((p / "mac.json").read_text())
    base = json.loads((p / group["roster"]).read_text())
    group["roster"] = "trial-roster.json"
    changed = pick(base, json.loads(sys.argv[1]))
    label(base, group, changed)
    Path("/tmp/trial-roster.json").write_text(json.dumps(base))
    Path("/tmp/trial-lineup.json").write_text(json.dumps(group))
    print(json.dumps(changed))
