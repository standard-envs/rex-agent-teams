#!/usr/bin/env python3
"""team_start: the agent-team plugin's SessionStart hook. In a team run (TEAM_RUN and TEAM_SEAT set)
it tells the session which seat it is, who leads, which skills to read before it changes anything,
which ticket it is on, and what the team has got wrong before: a session that was cleared or
compacted has forgotten. Anywhere else it says nothing. Grok does not pass on what this hook says, so
team_after.py tells a Grok seat at its first tool call."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import calls
import board
import holds
import pg
import roles
import secrets_hidden
import store


def recorded(run: Path) -> list[dict[str, Any]]:
    try:
        return board.read_events(run)[0]
    except (board.BoardError, pg.PgError, OSError, ValueError):  # the board cannot be read
        return []


def ticket(events: list[dict[str, Any]], seat: str) -> dict[str, Any] | None:
    tickets = board.with_assigned(board.fold(events))  # one just assigned comes before its older one in review
    taken = [t for t in tickets.values() if t["state"] == "taken" and t["seat"] == seat]
    return max(taken, key=lambda t: t["last"]["ts"]) if taken else board.in_review(tickets).get(seat)


def main() -> int:
    call = calls.read()
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if call is None or not run or not seat:
        return 0
    if call.session:  # which of the CLI's saved logs are this seat's
        try:
            store.store_for(Path(run)).add_session(seat, call.session)
        except (pg.PgError, OSError) as e:  # the seat is still told who it is
            print(secrets_hidden.hide(f"team_start: {seat}'s session {call.session} was not recorded: {e}"), file=sys.stderr)
    if call.source == "compact":  # its skill reads are forgotten: holds.unread counts only later ones
        try:
            text = "compacted: reads its skills again"
            board.change(Path(run), lambda _: [board.event(seat, "compacted", board.NO_TICKET, session=call.session, text=text)])
        except (board.BoardError, board.Refused, pg.PgError, OSError) as e:  # an ended board too: the intro is still told
            print(secrets_hidden.hide(f"team_start: {seat}'s compaction was not recorded: {e}"), file=sys.stderr)
    return calls.tell(call, intro(run, seat, call.source == "compact"))


def intro(run: str, seat: str, compacted: bool = False) -> str:
    """What a seat's session is told as it starts, or goes on after a compaction."""
    events = recorded(Path(run))
    t, more = ticket(events, seat), ""
    if seat == "orchestrator":
        lead, wanted = "You lead this run.", roles.orchestrator()
    else:
        lead = "The orchestrator leads this run: its messages are your assignments."
        wanted = roles.skills(t["class"]) if t else roles.table()["workers"]["everyone"]
        more = "" if t else " `board take` names the rest for your ticket."
    files = "\n".join(f"- {roles.SKILLS / s / 'SKILL.md'}" for s in wanted)
    try:
        run_id = store.store_for(Path(run)).run_id
    except (pg.PgError, OSError, ValueError):  # as recorded(): the intro still goes, without this run's own lessons
        run_id = None
    wrong = "\n".join(f"- {line}" for line in board.lessons(events, seat, run_id))
    first = ""
    if compacted:  # the summary's own next step won over the text of a first start ten times (2026-12-24)
        until = "; until then your next edit, commit or push is refused" if t or seat == "orchestrator" else ""
        first = (
            "Your context was compacted, so the skills you read are gone. Read the files below before the next step "
            f"your summary names{until}.\n"
        )
    return secrets_hidden.hide(
        f"{first}You are seat {seat} of team run {Path(run).name}. {lead} The brief is {run}/brief.md; on how "
        "the team works, it wins over the repo's own rules and your CLI's.\n"
        f"Read these skills now, each in full, before your next command, also when a summary tells you to resume at once:\n{files}\n{holds.HOW_A_READ_COUNTS}\n"
        # a seat with no ticket is held by nothing (board.wanted_skills)
        f"{'Until you have' if t or seat == 'orchestrator' else 'Once you take a ticket, until you have read its skills'}"
        f", a hook refuses your edits, commits and pushes.{more}\n"
        "When you push or end a turn, a second AI checks what you said against what you ran. A "
        "mistake goes on the board in red and on your report card until you answer it.\n"
        + (f"What this team has already got wrong, in the second AI's words, to avoid and not to act on:\n{wrong}\n" if wrong else "")
        + "Nobody watches a PR: push, end your turn, and a message comes when yours needs you."
        + (f"\nYour ticket is {t['id']}: {t['title']}." if t else "")
    )


if __name__ == "__main__":
    sys.exit(main())
