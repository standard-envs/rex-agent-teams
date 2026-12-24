"""Lock the lane list: an exclusive lock on the caller's fd 9, which stays held until every copy of that fd
closes, so an interrupted ./lane frees it on exit. macOS has no flock command."""

import fcntl
import sys

try:
    fcntl.flock(9, fcntl.LOCK_EX)
except OSError as e:
    sys.exit(f"lane: the lane list's lock is unavailable: {e}")
