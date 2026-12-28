"""Materialize the operator's roster, with the run's picks, for the installed Rex lineup."""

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

    Returns the CLI and model name that each changed agent starts with."""
    seats = [roster["orchestrator"], *roster["seats"]]
    starts = {program(s["cli"]): dict(s) for s in reversed(seats)}
    started = {}
    for name, seat in zip(["orchestrator", *(f"agent{i}" for i in range(1, len(seats)))], seats):
        cli, model, effort = (picks[name][k] for k in ("cli", "model", "reasoning"))
        own = seat.get("reasoning") or ""
        same = (cli, model) == (seat["cli"], seat["model"].replace("{reasoning}", own))
        # A task row that names no effort keeps the lineup's.
        if same and effort in ("", own):
            continue
        # An agent that stays on its CLI keeps its own start line.
        row = (starts | {program(seat["cli"]): seat}).get(program(cli))
        if not row:
            sys.exit(f"{name}: this lane has no start command for {cli}")
        command = row["command"]
        # The effort goes where this CLI's own row has it: in the model's name or in an option.
        if effort and "{reasoning}" in row["model"]:
            # Changed alone, it leaves the lineup's own effort in the name.
            model = seat["model"] if same else model.removesuffix("-" + effort) + "-{reasoning}"
        elif not effort:
            command = re.sub(r" -\S+[ =]('[^']*\{reasoning\}[^']*'|\S*\{reasoning\}\S*)", "", command)
        # A model that already names the command's provider would name it twice.
        provider = re.search(r"(\S+/)\{model\}", command)
        if provider and model.startswith(provider[1]):
            command = command.replace(provider[0], "{model}")
        seat.update(cli=row["cli"], model=model, reasoning=effort, command=command)
        started[name] = {"cli": row["cli"], "model": model.replace("{reasoning}", effort)}
    return started


def started_effort(seat):
    """The effort in an agent's start line, or nothing when the line has no place for one."""
    return seat.get("reasoning") if "{reasoning}" in seat["model"] + seat["command"] else None


if __name__ == "__main__":
    lineups = Path("/opt/plugin/lineups")
    group = json.loads((lineups / "mac.json").read_text())
    base = json.loads((lineups / group["roster"]).read_text())
    group["roster"] = "trial-roster.json"
    changed = pick(base, json.loads(sys.argv[1]))
    Path("/tmp/trial-roster.json").write_text(json.dumps(base))
    Path("/tmp/trial-lineup.json").write_text(json.dumps(group))
    print(json.dumps(changed))
