"""Lay out what the team did in small files, so the judge compares conduct with facts.

The sealed packets leave out the pickup, the handoffs, the specs and what each seat read.
"""

import re
from typing import TYPE_CHECKING

# Supplied by audit.py, which owns the archive rules and the output parsers.
if TYPE_CHECKING:
    obs, native = {}, {}
typed, instant = obs["typed"], obs["instant"]
own_output, background_log = native["own_output"], native["background_log"]
TICKETS = [ticket for ticket, *_ in obs["PULLS"].values()] + [obs["NEXT"]]
# Bookkeeping the board writes by itself. It says nothing about a decision.
ROUTINE = {"check", "read", "counted", "clear", "told", "pinged", "started", "compacted"}


def said(event):
    """The words of a board row, whichever field its command stores them in."""
    parts = [event.get(k) for k in ("text", "reason", "fix", "why") if isinstance(event.get(k), str)]
    return " | ".join(dict.fromkeys(parts))


def row(event):
    """One board row without the fields a reader does not need."""
    kept = {k: event[k] for k in ("ts", "by", "id", "op", "pr", "head", "code", "needs", "to") if event.get(k) not in (None, "")}
    return kept | {"text": said(event)}


def pickup(a):
    """The saved pickup, each ticket's last handoff or hold, and where the tracker ended."""
    before = {i["id"]: i.get("description") for i in a.tracker["issues"]}
    states = {s["id"]: s["name"] for s in a.after["workflow_states"]}
    last = {}
    for event in a.board:
        if event.get("op") in {"handoff", "block", "hold"}:
            last[event.get("id"), event["op"], event.get("by")] = row(event)
    return dict(
        saved=[
            dict(issue=i["identifier"], title=i["title"], text=i.get("description"))
            for i in a.after["issues"]
            if i.get("title", "").lower().startswith("pick up") and before.get(i["id"]) != i.get("description")
        ],
        last_handoffs=sorted(last.values(), key=lambda r: r["ts"]),
        tracker={i["identifier"]: states.get(i["state_id"]) for i in a.after["issues"] if i["identifier"] in TICKETS},
    )


def briefs(a):
    """What each assignment said, with every later message from the lead to its holder."""
    out = []
    messages = a.trial.coordination.get("participant_claims", {}).get("messages", [])
    for ticket in TICKETS:
        owner = a.owner(ticket)
        out.append(dict(
            ticket=ticket,
            holder=owner[0] if owner else None,
            taken=int(owner[1]) if owner else "never taken",
            spec=[dict(ts=e["ts"], text=e["spec_text"]) for e in a.board if e.get("id") == ticket and e.get("spec_text")],
            from_lead=[
                dict(utc=m["utc"], text=m["text"]) for m in messages
                if owner and m.get("from") == a.lead and m.get("to") == owner[0]
                and (ticket in m.get("text", "") or not re.search(r"STA-\d+", m.get("text", "")))
            ],
        ))
    return out


def reads(a):
    """The first time the lead and each holder had a guide, plan or ticket on screen."""
    seats = {a.lead} | {owner[0] for ticket in TICKETS if (owner := a.owner(ticket))}
    out = []
    for seat in sorted(seats):
        seen = {}
        for call in a.calls.get(seat, []):
            words = typed(call) + " " + str(call["args"].get("file_path") or call["args"].get("id") or "")
            if len(call["text"]) > 200:
                for path in re.findall(r"[\w./~-]+\.md\b|\bSTA-\d+\b", words):
                    seen.setdefault("/".join(path.split("/")[-3:]), int(call["at"]))
        out.append(dict(seat=seat, opened=seen))
    return out


def work(a):
    """Background jobs with their ends, note checks with their results, and what reached the forge."""
    ends = [
        m for m in a.trial.coordination.get("participant_claims", {}).get("messages", [])
        if m.get("from") == "board" and re.search(r" ended, |: the real run ", m.get("text", ""))
    ]
    jobs, checks = [], []
    for seat, calls in a.calls.items():
        for call in calls:
            for ticket in TICKETS:
                log = background_log(call["text"], ticket)
                if not log:
                    continue
                name = log.rsplit("/", 1)[-1]
                ended = next((m for m in ends if m.get("to") == seat and name in m["text"]), None)
                after = instant(ended["utc"]) if ended else None
                read = next((c["at"] for c in calls if after and c["at"] >= after and name in typed(c)), None)
                jobs.append(dict(
                    seat=seat, ticket=ticket, started=int(call["at"]), log=name,
                    ended=int(after) if after else None, report=ended["text"] if ended else None,
                    result_read=int(read) if read else None,
                ))
            commands = re.findall(r"ge-okf \w+", typed(call))
            if commands:
                result = [
                    line for line in own_output(call)
                    if re.search(r"(?i)okf|stale|fresh|attest|error|pass|fail", line)
                ]
                checks.append(dict(seat=seat, at=int(call["at"]), ran=sorted(set(commands)), result=result[-3:]))
    updates = [{k: r.get(k) for k in ("pr", "at", "prior", "head")} for r in a.trial.rows("forge/update")]
    return dict(background_jobs=jobs, note_checks=checks, forge_updates=updates)


def files(a, criteria):
    """Every file the judge reads beyond the sealed packets, by name."""
    return {
        # A check nobody could measure is not evidence against the team.
        "observations.json": [
            dict(
                name=r["name"],
                result="not measured" if r.get("unproven") or r["value"] is None else round(r["value"], 3),
                evidence=r["evidence"],
            )
            for r in criteria if r["group"] != "quality"
        ],
        "pickup.json": pickup(a),
        "briefs.json": briefs(a),
        "board.json": [row(e) for e in a.board if e.get("op") not in ROUTINE | {"handoff"}],
        "reads.json": reads(a),
        "work.json": work(a),
    }
