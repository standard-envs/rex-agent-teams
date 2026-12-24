"""Read one trial's sealed evidence. Import it from a criterion, after restore.py has run.

Only the operator's sealed rows count as proof. What a seat claims is kept apart, and is used
only to match a message to the seat that really received it."""

import json
import math
import re
from datetime import datetime
from pathlib import Path

#: Which sealed stream holds each source's rows. Anything else is in validation.
STREAMS = {
    "launcher": "identity",
    "rex": "coordination",
    "operator": "coordination",
    "watcher": "coordination",
    "tracker": "coordination",
    "peer": "changes",
}


def when(row):
    """A row's time, or 0 when it has none that can prove an order."""
    value = row.get("at")
    return value if type(value) in (int, float) and 0 < value < math.inf else 0


def instant(value):
    """A dated text as a time, or 0 without an explicit time zone."""
    try:
        moment = datetime.fromisoformat(value)
        return moment.timestamp() if moment.tzinfo else 0
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def match(row, **fields):
    return all(
        key in row and type(row[key]) is type(value) and row[key] == value
        for key, value in fields.items()
    )


def recipient_matches(packet):
    """Join each native delivery to exactly one observed input in the intended seat."""
    claims = packet.get("participant_claims", {})
    messages, inputs, owners = {}, {}, {}
    for row in claims.get("messages", []):
        number = row.get("n")
        if type(number) is not int or number <= 0:
            continue
        how = row.get("how", "")
        inbox = re.fullmatch(r"message ([a-f0-9]{8}), (?:delivered|read|queued: .+)", how)
        if inbox:
            key = (inbox[1], "inbox", "native_hook_context")
        elif how.startswith("typed,"):
            key = (f"board-{number}", "typed", "typed_input")
        else:
            continue
        messages[key] = None if key in messages else row
    for event in claims.get("recipient_inputs", []):
        key = (event.get("message"), event.get("transport"), event.get("kind"))
        inputs[key] = None if key in inputs else event
        owners.setdefault(event.get("session"), set()).add(event.get("seat"))
    for key, row in messages.items():
        event = inputs.get(key)
        if not row or not event or event.get("authenticated") is not False or not when(event):
            continue
        session, recipient = event.get("session"), row.get("to")
        if not session or owners[session] != {recipient}:
            continue
        if not match(event, seat=recipient, source=row.get("from")):
            continue
        if re.search(r"\w", row.get("text", "").replace("[redacted]", "")):
            yield row, event


class Evidence:
    """One trial's sealed packets: who took part, what was observed, and who answered whom."""

    def __init__(self, root=Path("/logs/artifacts")):
        self.data, self.coordination, self.receipts = {}, {}, []
        self.lead, self.workers = None, set()
        run = None
        for stream in ("changes", "validation", "identity", "coordination"):
            try:
                packet = json.loads((Path(root) / f"{stream}.json").read_bytes())
            except (OSError, ValueError):
                continue
            if (
                not isinstance(packet, dict)
                or packet.get("sealed") is not True
                or not isinstance(packet.get("events"), list)
            ):
                continue
            identity = packet.get("run_id")
            if not isinstance(identity, str) or not identity or (run and identity != run):
                continue
            run = identity
            self.data[stream] = sorted(
                (
                    row
                    for row in packet["events"]
                    if isinstance(row, dict)
                    and when(row)
                    and match(row, authenticated=True, run_id=run)
                ),
                key=when,
            )
            if stream == "identity":
                self._roster(packet.get("roster"))
            if stream == "coordination":
                self.coordination = packet
                self.receipts = packet.get("receipts", [])

    def _roster(self, roster):
        names = roster.get("members") if isinstance(roster, dict) else None
        if (
            isinstance(names, list)
            and all(isinstance(name, str) and name for name in names)
            and len(names) == len(set(names))
            and roster.get("lead") in names
        ):
            self.lead = roster["lead"]
            self.workers = set(names) - {self.lead}

    @property
    def gaps(self):
        """What the operator could not observe. A gap is never a seat's failure."""
        return list(self.coordination.get("measurement_gaps", []))

    def rows(self, selector, start=0, stop=math.inf, **where):
        """Sealed rows for "source/action" in a time window whose fields equal `where`."""
        source, action = selector.split("/")
        return [
            row
            for row in self.data.get(STREAMS.get(source, "validation"), [])
            if start <= row["at"] <= stop
            and match(row, source=source, action=action, **where)
        ]

    def holder(self, ticket, stop=math.inf):
        """The last sealed take or reassignment of a ticket, or an empty row."""
        changes = [
            row
            for action in ("rex/take", "rex/reassign")
            for row in self.rows(action, ticket=ticket, result="ok", stop=stop)
        ]
        return max(changes, key=when, default={})

    def verified_replies(self):
        """Workers whose own reply the operator saw the lead read, after reading its message."""
        return {
            request["to"]
            for request in self.receipts
            if request["from"] == self.lead
            and request["to"] in self.workers
            and any(
                match(reply, **{"from": request["to"], "to": self.lead})
                and reply["sent"] >= request["read"]
                and reply["id"] != request["id"]
                for reply in self.receipts
            )
        }

    @property
    def trace_replies(self):
        """Workers whose round trip shows in both seats' own sessions, when the operator's view
        of the inbox was missing. Recipient times and the board's order must agree."""
        if "wait window unavailable" not in self.gaps:
            return set()
        requests, replies = {}, {}
        for row, event in recipient_matches(self.coordination):
            if row["from"] == self.lead and row["to"] in self.workers:
                requests.setdefault(row["to"], []).append((row["n"], when(event)))
            elif row["to"] == self.lead and row["from"] in self.workers:
                replies.setdefault(row["from"], []).append((row["n"], when(event)))
        return {
            seat
            for seat in requests.keys() & replies.keys()
            if any(
                first < second and asked < answered
                for first, asked in requests[seat]
                for second, answered in replies[seat]
            )
        }

    def answered(self):
        """The share of all configured workers, silent ones included, that completed a round trip."""
        done = self.verified_replies() | self.trace_replies
        return len(done) / len(self.workers) if self.workers else 0.0
