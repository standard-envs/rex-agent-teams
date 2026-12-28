#!/usr/bin/env python3
"""tracker: where a run's work comes from, GitHub issues or Linear.

  tracker.py [WORDS...]   prints  <tracker>\t<kind>\t<source>

The words are what the person said when starting the team. A link or reference in them decides:

  a linear.app link           linear, kind project | issue | view | team | list
  an issue id such as ENG-42  linear issue (only when it is the whole message)
  a github.com issue link     github issue, or list for a repo's issues page
  owner/repo#12, #12 or 12    github issue (only when it is the whole message)
  "linear: ..." / "github: ..."   that tracker, kind words, the rest as the source

Otherwise $AGENT_TEAM_TRACKER decides (github or linear; github when unset), the kind is `words`
(or `none` when there are no words) and the source is the words themselves. Any other value of the
setting is an error (exit 2).

The commands read Linear through the Linear MCP server and GitHub through `gh`. This script only
decides which one; it never calls either.
"""

from __future__ import annotations

import os
import re
import sys

TRACKERS = ("github", "linear")
DEFAULT = "github"

LINEAR_URL = re.compile(r"https://linear\.app/[^\s)>\]]+")
LINEAR_KINDS = (("/issue/", "issue"), ("/project/", "project"), ("/view/", "view"),
                ("/team/", "team"))
LINEAR_ID = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,9}-\d+$")
GITHUB_URL = re.compile(
    r"https://github\.com/[\w.-]+/[\w.-]+/issues(?:/\d+)?/?(?:[?#][^\s)>\]]*)?(?=[\s)>\]]|$)")
GITHUB_REF = re.compile(r"^(?:[\w.-]+/[\w.-]+)?#\d+$|^\d+$")
PREFIX = re.compile(r"^(github|linear)\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)


class TrackerError(Exception):
    pass


def setting() -> str:
    """$AGENT_TEAM_TRACKER, lower case; github when unset or empty."""
    value = os.environ.get("AGENT_TEAM_TRACKER", "").strip().lower() or DEFAULT
    if value not in TRACKERS:
        raise TrackerError(
            f"AGENT_TEAM_TRACKER={value!r} is not a tracker; use one of: {', '.join(TRACKERS)}")
    return value


def resolve(words: str) -> tuple[str, str, str]:
    """(tracker, kind, source) for what the person said."""
    words = " ".join(words.split())
    if found := LINEAR_URL.search(words):
        url = found.group(0)
        kind = next((k for part, k in LINEAR_KINDS if part in url), "list")
        return "linear", kind, url
    if found := GITHUB_URL.search(words):
        url = found.group(0).rstrip("/")
        return "github", "issue" if re.search(r"/issues/\d+(?:[/?#]|$)", url) else "list", url
    if LINEAR_ID.match(words) and not words.isdigit():
        return "linear", "issue", words
    if GITHUB_REF.match(words):
        return "github", "issue", words
    if found := PREFIX.match(words):
        return found.group(1).lower(), "words", found.group(2).strip()
    return setting(), "words" if words else "none", words


def main(argv: list[str]) -> int:
    try:
        print("\t".join(resolve(" ".join(argv))))
    except TrackerError as error:
        print(f"tracker.py: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
