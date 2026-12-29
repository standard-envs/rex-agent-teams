#!/usr/bin/env python3
"""team_stop_failure: nudge the minder when a seat's turn ends on a model/API failure (Claude Code and Grok StopFailure)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import wake


def main() -> int:
    run = os.environ.get("TEAM_RUN")
    if run:
        wake.nudge(Path(run), "minder", b"t")
    return 0


if __name__ == "__main__":
    sys.exit(main())
