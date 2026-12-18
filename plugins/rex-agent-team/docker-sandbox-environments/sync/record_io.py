"""Host-side filters for lane. Never print a rejected row."""

import fcntl
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from secrets_hidden import hide  # noqa: E402


def checked():
    args = sys.argv[1:]
    if args == ["lock"]:
        fcntl.flock(9, fcntl.LOCK_EX)
        return
    data = sys.stdin.buffer.read().decode()
    if hide(data) != data or (data and not data.endswith("\n")):
        raise ValueError
    rows = data.split("\n")[:-1]
    if args == ["csv"]:
        if not rows or rows[0] != "lane,rex,ssh,board,updated":
            raise ValueError
        for row in rows[1:]:
            address = re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._-]*,ssh://([A-Za-z0-9][A-Za-z0-9._-]*)@sbx_cloud,"
                r"ssh \1@sbx_cloud,http://127\.0\.0\.1:([0-9]+)/,([0-9T:Z-]+)", row,
            )
            if not address or not 0 < int(address[2]) < 65536:
                raise ValueError
            datetime.strptime(address[3], "%Y-%m-%dT%H:%M:%SZ")
    elif args in (["stats", "lane"], ["stats", "all"]):
        for row in rows:
            if not re.fullmatch(r"[1-9][0-9]*\|(count|server|trunk|model|checker|idle|wrap|queue|unknown)\|"
                                r"([0-9]+|missing|unmatched)\|[1-9][0-9]*\|[0-9]+", row):
                raise ValueError
            _, kind, _, total, repeats = row.split("|")
            if int(repeats) > int(total) or (kind != "count" and repeats != "0"):
                raise ValueError
        data = f"{args[1]}|{datetime.now(UTC):%FT%TZ}\n" + data
    else:
        raise ValueError
    sys.stdout.write(hide(data))


try:
    checked()
except (ValueError, OSError):
    sys.exit("lane: invalid record or lock unavailable")
