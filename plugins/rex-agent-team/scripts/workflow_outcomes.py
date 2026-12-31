"""Summarize a run's board for the workflow end event."""

import json
import os
import re
import sys
from pathlib import Path

import secrets_hidden

GRADED = ("outcome", "round", "finding", "reopen", "regression", "mistake", "wrong")
CARD_COUNTS = (*GRADED, "pr_rounds")
CARD_FIELDS = {*CARD_COUNTS, "seat", "models"}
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


def mask_labels(cards):
    """Remove disallowed labels and mask credentials before a report is sent."""
    secrets = secrets_hidden.own()

    def mask(label):
        """Replace the whole label when the secret masker changes it."""
        return label if secrets_hidden.hide(label, secrets) == label else "[redacted:credential]"

    for card in cards:
        card["seat"] = mask(card["seat"]) if valid(card["seat"], HOME) else "other"
        card["models"] = [mask(model) for model in card["models"] if valid(model, PATH_OR_ENV)]


def saved_outcomes(path):
    """Read a saved report with the workflow's fields and mask its labels locally."""

    def count(value):
        """Accept JSON integers of zero or more."""
        return type(value) is int and value >= 0

    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.keys() != {"counts", "seats"}:
        return None
    counts, seats = report["counts"], report["seats"]
    if (
        not isinstance(counts, dict)
        or counts.keys() != set(GRADED)
        or not all(count(value) for value in counts.values())
        or not isinstance(seats, list)
    ):
        return None
    for card in seats:
        if (
            not isinstance(card, dict)
            or card.keys() != CARD_FIELDS
            or not isinstance(card["seat"], str)
            or not isinstance(card["models"], list)
            or not all(isinstance(model, str) for model in card["models"])
            or not all(count(card[key]) for key in CARD_COUNTS)
        ):
            return None
    mask_labels(seats)
    return report


def outcomes(record, omit_empty=False):
    """Count graded events in the current run and attribute them to their seats."""
    import board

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
    mask_labels(seats.values())
    return {"counts": counts, "seats": [seats[seat] for seat in sorted(seats)]}


def main(args):
    """Advertise collection support, read a board, or sanitize a saved report."""
    match args:
        case ["--capabilities"]:
            print("masked-omit-empty-v1")
            return 0
        case ["--sanitize", path]:
            try:
                report = saved_outcomes(Path(path))
            except (OSError, ValueError, RecursionError):
                return 1
            if report is None:
                return 1
        case [] | ["--omit-empty"]:
            import store

            report = outcomes(store.store_for(Path(os.environ["TEAM_RUN"])), omit_empty=bool(args))
        case _:
            return 2
    if report is not None:
        print(json.dumps(report, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
