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
        same = (cli, model) == (seat["cli"], eff_existing)
        if same and effort in ("", own):
            continue
        row = (starts | {program(seat["cli"]): seat}).get(program(cli))
        if not row:
            sys.exit(f"{name}: this lane has no start command for {cli}")
        command = row["command"]
        if effort and "{reasoning}" in row["model"]:
            model = re.sub(r"-(low|medium|high|xhigh)$", "", model) + "-{reasoning}"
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


def started_effort(seat):
    """The effort in an agent's start line, or nothing when the line has no place for one."""
    return seat.get("reasoning") if "{reasoning}" in seat["model"] + seat["command"] else None


if __name__ == "__main__":
    p = Path("/opt/plugin/lineups")
    group = json.loads((p / "mac.json").read_text())
    base = json.loads((p / group["roster"]).read_text())
    group["roster"] = "trial-roster.json"
    changed = pick(base, json.loads(sys.argv[1]))
    Path("/tmp/trial-roster.json").write_text(json.dumps(base))
    Path("/tmp/trial-lineup.json").write_text(json.dumps(group))
    print(json.dumps(changed))
