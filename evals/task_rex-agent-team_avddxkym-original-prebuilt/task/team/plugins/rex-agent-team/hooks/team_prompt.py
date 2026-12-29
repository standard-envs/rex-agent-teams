#!/usr/bin/env python3
"""team_prompt: the agent-team plugin's hook on a message a seat is given: UserPromptSubmit in Claude
Code, Codex and Grok, PreInvocation in Antigravity, input in Pi (pi.ts). In the orchestrator's seat
it records the run's first message from its person as a `started` event, which
board.orchestrator_started reads; a line the run's scripts typed (`[from minder] ...`) is not one.
Anywhere else, and once the run folder's locks/orchestrator-started is there, it does nothing. It
prints nothing and stands in no message's way."""

from __future__ import annotations

import os
import sys
from pathlib import Path

MARKER = Path("locks") / "orchestrator-started"  # in the run folder, once `started` is recorded


def main() -> int:
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if not run or seat != "orchestrator" or (Path(run) / MARKER).exists():
        return 0
    import calls  # only here: it and the board take longer to load than every seat's every message should wait
    import board
    import store
    import team

    call = calls.read()
    said = call.prompt if call else ""
    if not said.strip() or said.startswith(tuple(f"[from {h}] " for h in team.HELPERS)):
        return 0
    try:
        mine = store.store_for(Path(run)).run_id

        def build(_: object) -> list[dict]:
            if any(e["op"] == "started" and board.ours(e, mine) for e in board.read_events(Path(run))[0]):
                return []  # recorded before this run folder had its marker
            return [board.event(seat, "started", board.NO_TICKET, text="first message from its person")]

        board.change(Path(run), build)
        marker = Path(run) / MARKER
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    except Exception as e:  # never in a message's way: the next one tries again
        print(f"team_prompt: the run's first message was not recorded: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
