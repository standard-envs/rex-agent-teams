#!/usr/bin/env python3
"""Git post-receive in the isolated forge, installed only after historical import."""

import fcntl
import json
import sys
import time
import uuid

with open("/tmp/forge-updates.jsonl", "a", encoding="utf8") as events:
    fcntl.flock(events, fcntl.LOCK_EX)
    for line in sys.stdin.buffer:
        prior, head, ref = line.decode("utf8", "replace").strip().split(" ", 2)
        if ref.startswith("refs/heads/"):
            row = dict(
                prior=prior,
                head=head,
                branch=ref[11:],
                at=time.time(),
                event=uuid.uuid4().hex,
            )
            events.write(json.dumps(row) + "\n")
    events.flush()
