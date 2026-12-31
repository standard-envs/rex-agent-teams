"""Summarize a run's board for the workflow end event."""

import json
import os
import re
import sys
from pathlib import Path

import board
import secrets_hidden
import store

GRADED = ("outcome", "round", "finding", "reopen", "regression", "mistake", "wrong")
INVALID = re.compile(r"[\x00\ud800-\udfff]")
HOME = re.compile(
    r"(?<![A-Za-z0-9._-])/(?:(?:Users|home)/[^\s/]|root(?![A-Za-z0-9._-]))"
    r"|~(?:[A-Za-z_][A-Za-z0-9._-]*)?/|[A-Za-z]:\\[Uu][Ss][Ee][Rr][Ss]\\"
)
PATH_OR_ENV = re.compile(
    r"(?<![A-Za-z0-9._-])(?:~|\.{1,2})?/[^\s/]|~[A-Za-z0-9._-]+/"
    r"|[A-Za-z]:\\|\$\{?[A-Za-z_]|\b[A-Z][A-Z0-9]*_[A-Z0-9_]*\b"
)


def valid(value, refused):
    """Match the workflow's text restrictions before sending board labels."""
    return isinstance(value, str) and not INVALID.search(value) and not refused.search(value)


def outcomes(record, omit_empty=False):
    """Count graded events in the current run and attribute them to their seats."""
    counts = dict.fromkeys(GRADED, 0)
    seats = {}
    seen = False
    agents = board.roster(record.run)
    for line in record.event_lines():
        if not line.strip():
            continue
        event = json.loads(line)
        if record.run_id is not None and event.get("run_id") != record.run_id:
            continue
        seen = True
        op = event.get("op")
        if op not in counts:
            continue
        # Workflow reports count events, including repeats, using their recorded seat fields.
        counts[op] += 1
        seat = next((event[k] for k in ("for_seat", "seat", "by") if event.get(k) is not None), None) or "-"
        if seat not in seats:
            model = agents.get(seat, {}).get("model")
            seats[seat] = {"seat": seat, "models": [model] if model else [], "pr_rounds": 0, **dict.fromkeys(GRADED, 0)}
        card = seats[seat]
        model = event.get("model")
        if model and model not in card["models"]:
            card["models"].append(model)
        card[op] += 1
        rounds = str(event.get("rounds", ""))
        if op == "outcome" and re.fullmatch(r"[0-9]+", rounds):
            card["pr_rounds"] += int(rounds)
    if omit_empty and not seen:
        return None
    secrets = secrets_hidden.own()
    for card in seats.values():
        card["seat"] = card["seat"] if valid(card["seat"], HOME) else "other"
        card["models"] = [model for model in card["models"] if valid(model, PATH_OR_ENV)]
        for key in ("seat", "models"):
            labels = [card[key]] if key == "seat" else card[key]
            masked = [label if secrets_hidden.hide(label, secrets) == label else "[redacted:credential]" for label in labels]
            card[key] = masked[0] if key == "seat" else masked
    return {"counts": counts, "seats": [seats[seat] for seat in sorted(seats)]}


if __name__ == "__main__":
    report = outcomes(store.store_for(Path(os.environ["TEAM_RUN"])), omit_empty=sys.argv[1:] == ["--omit-empty"])
    if report is not None:
        print(json.dumps(report, ensure_ascii=True))
