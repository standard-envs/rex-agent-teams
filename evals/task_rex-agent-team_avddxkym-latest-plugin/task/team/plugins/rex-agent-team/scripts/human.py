"""human: who the team's person is, from one setting.

$AGENT_TEAM_HUMAN names them ("Sam"). Their seat on the board is that name in lower case (`sam`),
and the board, the specs and the seats' messages say the name. Unset, the seat is `user` and the
text says "the user".
"""

from __future__ import annotations

import os
import re

DEFAULT_SEAT = "user"
DEFAULT_NAME = "the user"


def _raw() -> str:
    return re.sub(r"\s+", " ", os.environ.get("AGENT_TEAM_HUMAN", "")).strip()


def name() -> str:
    """How the board and messages say the person: their name, or "the user"."""
    return _raw() or DEFAULT_NAME


def title() -> str:
    """name() at the start of a sentence."""
    n = name()
    return n[:1].upper() + n[1:]


def seat() -> str:
    """The person's seat: the name in lower case, spaces as dashes, or `user`."""
    s = re.sub(r"[^a-z0-9._-]", "", _raw().lower().replace(" ", "-"))
    return s if s[:1].isalpha() else DEFAULT_SEAT
