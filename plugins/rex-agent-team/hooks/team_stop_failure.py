#!/usr/bin/env python3
"""team_stop_failure: record a StopFailure cooldown marker and nudge the minder (Claude Code and Grok StopFailure)."""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import inbox
import secrets_hidden
import team
import wake

# 46 rate-limit errors across 8 seats destroyed 14 messages over 4h49m (2026-12-26).
LONG_ERRORS = frozenset({"rate_limit", "billing_error", "authentication_failed"})
LONG_COOLDOWN = 600
SHORT_COOLDOWN = 60
RESET_AFTER = re.compile(
    r"reset\s+after\s+(?:(?P<d>\d+)d)?\s*(?:(?P<h>\d+)h)?\s*(?:(?P<m>\d+)m)?\s*(?:(?P<s>\d+)s)?",
    re.IGNORECASE,
)


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value)


def read_payload() -> dict[str, object]:
    try:
        raw = sys.stdin.read()
    except OSError:
        return {}
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def parse_cooldown(error: str, *texts: str) -> int:
    for text in texts:
        for m in RESET_AFTER.finditer(text or ""):
            if not any(m.group(k) for k in ("d", "h", "m", "s")):
                continue
            secs = (
                int(m.group("d") or 0) * 86400
                + int(m.group("h") or 0) * 3600
                + int(m.group("m") or 0) * 60
                + int(m.group("s") or 0)
            )
            if secs > 0:
                return secs
    return LONG_COOLDOWN if error.strip().lower() in LONG_ERRORS else SHORT_COOLDOWN


def write_marker(run: Path, seat: str, payload: dict[str, object]) -> Path:
    err = secrets_hidden.hide(" ".join(_as_text(payload.get("error")).split()))
    details = secrets_hidden.hide(" ".join(_as_text(payload.get("error_details")).split()))
    last_msg = secrets_hidden.hide(" ".join(_as_text(payload.get("last_assistant_message")).split()))
    detail = details or last_msg or err or "StopFailure"
    cooldown = parse_cooldown(err, details, last_msg)
    at = datetime.now(UTC)
    marker = {
        "seat": secrets_hidden.hide(seat),
        "error": err,
        "detail": detail,
        "at": at.isoformat(timespec="seconds"),
        "until": (at + timedelta(seconds=cooldown)).isoformat(timespec="seconds"),
    }
    path = run / "locks" / f"down-{team.safe_name(seat)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(marker) + "\n")
    tmp.replace(path)
    return path


def main() -> int:
    run = os.environ.get("TEAM_RUN")
    if not run:
        return 0
    run_dir = Path(run)
    seat = os.environ.get("TEAM_SEAT")
    if seat:
        try:
            write_marker(run_dir, seat, read_payload())
        except OSError:
            pass
        try:
            inbox.requeue_delivered(run_dir, seat)
        except OSError:
            pass
    wake.nudge(run_dir, "minder", b"t")
    return 0


if __name__ == "__main__":
    sys.exit(main())
