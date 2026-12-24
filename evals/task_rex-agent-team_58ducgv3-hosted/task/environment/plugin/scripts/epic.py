#!/usr/bin/env python3
"""epic: list, check, question and track an epic's spec folder (one spec file per PR).

  epic.py list EPIC_DIR [--tier T] [--json]
  epic.py check EPIC_DIR
  epic.py questions EPIC_DIR [--spec PR] [--json]
  epic.py status EPIC_DIR [--repo OWNER/REPO] [--json]

A spec is `EPIC_DIR/<pr>-<slug>.md` with YAML-style frontmatter between `---` lines: `pr`, `tier`
(a number, or `none` for work outside the lane order), `needs` and `unblocks`, `branch`, `status`
(`spec`, `held`, `closed` or `dropped`), and usually `worktree` and `test_db`, `class` (the step
class in the run's team.toml, which sets the rung of the seat that builds it) and `size` (the
estimated changed lines outside tests and lockfiles). Its first `# `
heading is its title. `00-README.md` and files that do not start with a digit are not specs.

A reference in `needs` or `unblocks` is a pr id (`04a`), a family (`24` when only `24a` and `24b`
exist: all of them), a tier (`Tier 4`: every spec in it), or `#1234`, a GitHub PR outside the epic.

list prints the specs in lane order: by tier (numbers first, `none` last), then by pr id.

check reports problems and exits 1 when there is one: a missing frontmatter key, a duplicate pr id, a
reference to nothing, a cycle in `needs`, or a missing required section (Why, Read first, Files to
change, Acceptance, Out of scope). It warns, without failing, when `unblocks` and `needs` disagree,
when a spec has no "Not verified" section, and when a question for the person carries no
recommendation.

questions is the Q&A round in one list: every open item under each spec's "For ..." section (an
item is answered once it starts "Settled" or "Answered"), whether it carries a recommendation, and how
many "Not verified" points each spec still has open (a point is settled once it starts with
"**Settled").

status reads every PR once (`gh pr list --state all`) and matches each spec's `branch` to a PR head:
merged, open, closed (no merged PR), or none. A spec is ready when nothing merged or open is on its
branch, its status is not held, closed or dropped, and everything it needs is merged (a `#1234` need
is looked up by number). It prints one row per spec and a summary line.

Python 3.14+ stdlib only; `status` shells out to `gh`. Exit 0 ok, 1 problems found, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import human

KEYS = ("pr", "tier", "needs", "unblocks", "branch", "status")
SECTIONS = ("Why", "Read first", "Files to change", "Acceptance", "Out of scope")
STOPPED = ("held", "closed", "dropped")
PR_ID = re.compile(r"^(\d+)([a-z]\w*)?$")
TIER_REF = re.compile(r"^tier\s+(\w+)$", re.IGNORECASE)
ITEM = re.compile(r"^\s{0,3}(?:\d+[.)]|[-*])\s+(.*)$")
ANSWERED = re.compile(
    r"^[\s*_]*(settled|answered)\b", re.IGNORECASE
)  # a leading marker only
# The questions only the person can answer: the first `## For ...` section of a spec (the
# template writes `## For the user`; a spec may name the person instead).
QUESTIONS = "For "
PR_LIMIT = "100000"  # gh pages through every PR; a repo can have more than 1000


class EpicError(Exception):
    """Bad input: exit 2."""


class Spec:
    """One spec file: its frontmatter, title, section headings and body."""

    def __init__(self, path: Path, meta: dict[str, Any], title: str, body: str):
        self.path, self.meta, self.title, self.body = path, meta, title, body
        self.sections = [
            ln[3:].strip() for ln in body.splitlines() if ln.startswith("## ")
        ]
        self.pr = str(meta.get("pr", ""))
        self.tier = str(meta.get("tier", "none"))
        self.cls = str(meta.get("class") or "") or None
        size = str(meta.get("size") or "")
        self.size = int(size) if size.isdigit() else None
        self.needs = [str(n) for n in as_list(meta.get("needs"))]
        self.unblocks = [str(n) for n in as_list(meta.get("unblocks"))]
        self.branch = str(meta.get("branch", ""))
        self.status = str(meta.get("status", ""))

    def order(self) -> tuple:
        """Lane order: numbered tiers first, then `none`; pr id within a tier."""
        tier = (0, int(self.tier)) if self.tier.isdigit() else (1, 0)
        return (*tier, *pr_key(self.pr))


def as_list(value: Any) -> list:
    """A frontmatter value as a list; empty for none, blank or []."""
    if value in (None, "", "none", []):
        return []
    return value if isinstance(value, list) else [value]


def pr_key(pr: str) -> tuple:
    """Sort key for a pr id: 4 < 4a < 4b < 10."""
    m = PR_ID.match(pr)
    return (int(m.group(1)), m.group(2) or "") if m else (10**9, pr)


def scalar(text: str) -> Any:
    """One frontmatter value: a [a, b] list or a bare or quoted string."""
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        return [scalar(x) for x in text[1:-1].split(",") if x.strip()]
    return text.strip("'\"")


def parse_spec(path: Path) -> Spec:
    """Read one spec file."""
    lines = path.read_text().splitlines()
    meta: dict[str, Any] = {}
    start = 0
    if lines and lines[0].strip() == "---":
        key = None
        for i, line in enumerate(lines[1:], 1):
            if line.strip() == "---":
                start = i + 1
                break
            item = line.strip()
            if (
                item.startswith("- ") and key is not None
            ):  # a block list: `needs:`, then `- 04a`
                if meta[key] == "":
                    meta[key] = []
                if isinstance(meta[key], list):
                    meta[key].append(scalar(item[2:]))
                continue
            if ":" in line and not line.startswith((" ", "\t", "#")):
                key, _, value = line.partition(":")
                key = key.strip()
                meta[key] = scalar(value)
        else:
            raise EpicError(f"{path.name}: frontmatter is not closed with ---")
    body = "\n".join(lines[start:])
    title = next((ln[2:].strip() for ln in lines[start:] if ln.startswith("# ")), "")
    return Spec(path, meta, title, body)


def load(epic: Path) -> list[Spec]:
    """Every spec in the folder, in lane order."""
    if not epic.is_dir():
        raise EpicError(f"{epic} is not a directory")
    paths = sorted(
        p
        for p in epic.glob("*.md")
        if p.name[:1].isdigit() and p.name != "00-README.md"
    )
    if not paths:
        raise EpicError(f"no spec files in {epic}")
    try:
        specs = [parse_spec(p) for p in paths]
    except (OSError, UnicodeDecodeError) as e:
        raise EpicError(f"cannot read a spec: {e}")
    return sorted(specs, key=Spec.order)


def resolve(ref: str, specs: list[Spec]) -> list[str] | None:
    """The pr ids a reference stands for; [] for an outside `#1234`; None when it names nothing."""
    if ref.startswith("#"):
        return []
    prs = [s.pr for s in specs]
    if ref in prs:
        return [ref]
    if ref.isdigit():
        family = [p for p in prs if PR_ID.match(p) and PR_ID.match(p).group(1) == ref]
        return family or None
    m = TIER_REF.match(ref)
    if m:
        return [s.pr for s in specs if s.tier == m.group(1)] or None
    return None


def section(spec: Spec, name: str) -> str:
    """The text under the first `## <name>...` heading, up to the next `## `."""
    out, inside = [], False
    for line in spec.body.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip().startswith(name)
            continue
        if inside:
            out.append(line)
    return "\n".join(out)


def items(text: str) -> list[str]:
    """List items in a section, each joined with its indented continuation lines."""
    out: list[str] = []
    for line in text.splitlines():
        m = ITEM.match(line)
        if m:
            out.append(m.group(1).strip())
        elif out and line.startswith((" ", "\t")) and line.strip():
            out[-1] += " " + line.strip()
        elif (
            line.strip()
            and not line.startswith((" ", "\t"))
            and out
            and not out[-1].endswith("\n")
        ):
            out[-1] += "\n"  # a paragraph ends the run of items
    return [i.strip() for i in out]


def has_section(spec: Spec, name: str) -> bool:
    """Whether the spec has a `## <name>...` heading."""
    return any(s.startswith(name) for s in spec.sections)


def recommends(item: str) -> bool:
    """Whether a question for the person carries a recommendation."""
    return bool(re.search(r"\brecommend", item, re.IGNORECASE))


# ----------------------------------------------------------------------------------------- check


def problems(specs: list[Spec]) -> tuple[list[str], list[str]]:
    """Errors and warnings for the whole spec set."""
    errors, warnings = [], []
    by_pr: dict[str, Spec] = {}
    for s in specs:
        missing = [k for k in KEYS if k not in s.meta]
        if missing:
            errors.append(f"{s.path.name}: frontmatter lacks {', '.join(missing)}")
        if s.pr in by_pr:
            errors.append(f"{s.path.name}: pr {s.pr} is also {by_pr[s.pr].path.name}")
        by_pr.setdefault(s.pr, s)
        for name in SECTIONS:
            if not has_section(s, name):
                errors.append(f"{s.path.name}: no '## {name}' section")
        if not has_section(s, "Not verified"):
            warnings.append(f"{s.path.name}: no '## Not verified' section")
        for item in items(section(s, QUESTIONS)):
            if not recommends(item) and not ANSWERED.search(item):
                warnings.append(
                    f"{s.path.name}: a question for {human.name()} has no recommendation: {item[:70]}"
                )
    for s in specs:
        for field, refs in (("needs", s.needs), ("unblocks", s.unblocks)):
            for ref in refs:
                if resolve(ref, specs) is None:
                    errors.append(f"{s.path.name}: {field} {ref!r} names no spec")
        for ref in s.unblocks:
            for pr in resolve(ref, specs) or []:
                other = by_pr[pr]
                needed = {p for n in other.needs for p in resolve(n, specs) or []}
                if s.pr not in needed:
                    warnings.append(
                        f"{s.path.name}: unblocks {pr}, but {pr} does not need {s.pr}"
                    )
    errors += cycles(specs, by_pr)
    return errors, warnings


def cycles(specs: list[Spec], by_pr: dict[str, Spec]) -> list[str]:
    """Every loop in `needs`, each reported once."""
    found, state = [], {}

    def visit(pr: str, path: list[str]) -> None:
        state[pr] = "open"
        for ref in by_pr[pr].needs:
            for need in resolve(ref, specs) or []:
                if state.get(need) == "open":
                    found.append(
                        "needs cycle: " + " -> ".join(path[path.index(need) :] + [need])
                    )
                elif need not in state:
                    visit(need, path + [need])
        state[pr] = "done"

    for pr in by_pr:
        if pr not in state:
            visit(pr, [pr])
    return found


# ------------------------------------------------------------------------------------- questions


def questions(specs: list[Spec]) -> list[dict[str, Any]]:
    """Per spec: its open questions for the person and its open and settled Not verified points."""
    rows = []
    for s in specs:
        asked = [i for i in items(section(s, QUESTIONS)) if not ANSWERED.search(i)]
        points = items(section(s, "Not verified"))
        settled = [p for p in points if p.lower().startswith("**settled")]
        rows.append(
            {
                "pr": s.pr,
                "title": s.title,
                "file": s.path.name,
                "for_human": [
                    {"text": q, "recommendation": recommends(q)} for q in asked
                ],
                "not_verified_open": len(points) - len(settled),
                "not_verified_settled": len(settled),
            }
        )
    return rows


# ---------------------------------------------------------------------------------------- status


def pull_requests(repo: str | None) -> list[dict[str, Any]]:
    """Every PR's number, state and head branch, in one gh call."""
    cmd = ["gh", "pr", "list", "--state", "all", "--limit", PR_LIMIT]
    cmd += ["--json", "number,state,headRefName"] + (["--repo", repo] if repo else [])
    try:
        r = subprocess.run(cmd, check=False, capture_output=True, text=True)
    except FileNotFoundError:
        raise EpicError("gh not found")
    if r.returncode != 0:
        raise EpicError(f"gh pr list failed: {(r.stderr or r.stdout).strip()[-300:]}")
    try:
        return json.loads(r.stdout)
    except ValueError as e:
        raise EpicError(f"gh pr list did not return JSON: {e}")


def track(specs: list[Spec], prs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each spec's PR state on GitHub, what it still waits on, and whether it is ready."""
    by_branch: dict[str, list[dict[str, Any]]] = {}
    merged_numbers = {f"#{p['number']}" for p in prs if p.get("state") == "MERGED"}
    for p in prs:
        by_branch.setdefault(p.get("headRefName", ""), []).append(p)
    state = {}
    for s in specs:
        states = (
            {p["state"] for p in by_branch.get(s.branch, [])} if s.branch else set()
        )
        state[s.pr] = (
            "merged"
            if "MERGED" in states
            else "open"
            if "OPEN" in states
            else "closed"
            if states
            else "none"
        )
    rows = []
    for s in specs:
        waiting = []
        for ref in s.needs:
            if ref.startswith("#"):
                if ref not in merged_numbers:
                    waiting.append(ref)
                continue
            if any(state.get(pr) != "merged" for pr in resolve(ref, specs) or [ref]):
                waiting.append(ref)
        github = state[s.pr]
        rows.append(
            {
                "tier": s.tier,
                "pr": s.pr,
                "title": s.title,
                "file": s.path.name,
                "branch": s.branch,
                "status": s.status,
                "github": github,
                "prs": [f"#{p['number']}" for p in by_branch.get(s.branch, [])]
                if s.branch
                else [],
                "waiting_on": waiting,
                "ready": github in ("none", "closed")
                and s.status not in STOPPED
                and not waiting,
            }
        )
    return rows


# ------------------------------------------------------------------------------------------ main


def table(head: list[str], rows: list[list[str]]) -> str:
    """Plain aligned columns."""
    w = [max(len(str(c)) for c in col) for col in zip(head, *rows)]
    lines = [head, *rows]
    return "\n".join(
        "  ".join(str(c).ljust(n) for c, n in zip(r, w)).rstrip() for r in lines
    )


def cmd_list(args: argparse.Namespace) -> int:
    specs = [
        s for s in load(Path(args.epic)) if args.tier is None or s.tier == args.tier
    ]
    rows = [
        {
            "tier": s.tier,
            "pr": s.pr,
            "title": s.title,
            "needs": s.needs,
            "status": s.status,
            "file": s.path.name,
        }
        for s in specs
    ]
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    cells = [
        [r["tier"], r["pr"], r["title"][:60], ",".join(r["needs"]) or "-", r["status"]]
        for r in rows
    ]
    print(table(["tier", "pr", "title", "needs", "status"], cells))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    specs = load(Path(args.epic))
    errors, warnings = problems(specs)
    for line in errors:
        print(f"error: {line}")
    for line in warnings:
        print(f"warn: {line}")
    print(f"{len(specs)} specs, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def cmd_questions(args: argparse.Namespace) -> int:
    specs = load(Path(args.epic))
    if args.spec:
        specs = [s for s in specs if s.pr == args.spec]
        if not specs:
            raise EpicError(f"no spec with pr {args.spec}")
    rows = questions(specs)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    asked = bare = open_points = settled = 0
    for r in rows:
        open_points += r["not_verified_open"]
        settled += r["not_verified_settled"]
        if not r["for_human"]:
            continue
        print(f"## {r['pr']}: {r['title']}  ({r['file']})")
        for n, q in enumerate(r["for_human"], 1):
            asked += 1
            mark = "" if q["recommendation"] else "  [no recommendation]"
            bare += not q["recommendation"]
            print(f"{r['pr']}.{n} {q['text']}{mark}")
        print()
    with_points = sum(1 for r in rows if r["not_verified_open"])
    print(
        f"{asked} questions for {human.name()} in {sum(1 for r in rows if r['for_human'])} specs, "
        f"{bare} without a recommendation; {open_points} points not verified in "
        f"{with_points} specs, {settled} settled"
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    rows = track(load(Path(args.epic)), pull_requests(args.repo))
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    cells = []
    for r in rows:
        github = r["github"] + (f" {' '.join(r['prs'])}" if r["prs"] else "")
        if r["ready"]:
            nxt = "ready"
        elif r["waiting_on"] and r["github"] in ("none", "closed"):
            nxt = f"needs {','.join(r['waiting_on'])}"
        else:
            nxt = r["status"]
        cells.append([r["tier"], r["pr"], r["title"][:50], github, nxt])
    print(table(["tier", "pr", "title", "github", "next"], cells))
    count = {k: sum(r["github"] == k for r in rows) for k in ("merged", "open")}
    ready = [r["pr"] for r in rows if r["ready"]]
    print(
        f"{len(rows)} specs: {count['merged']} merged, {count['open']} open, "
        f"{len(ready)} ready: {', '.join(ready) or '-'}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="List, check, question and track an epic's specs."
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    li = sub.add_parser("list", help="the specs in lane order")
    li.add_argument("epic", metavar="EPIC_DIR")
    li.add_argument("--tier")
    li.add_argument("--json", action="store_true")
    ch = sub.add_parser("check", help="problems in the spec set")
    ch.add_argument("epic", metavar="EPIC_DIR")
    qu = sub.add_parser(
        "questions", help="every open question for the person, and open points per spec"
    )
    qu.add_argument("epic", metavar="EPIC_DIR")
    qu.add_argument("--spec", metavar="PR")
    qu.add_argument("--json", action="store_true")
    st = sub.add_parser(
        "status", help="each spec's PR state on GitHub, and what is ready"
    )
    st.add_argument("epic", metavar="EPIC_DIR")
    st.add_argument("--repo", metavar="OWNER/REPO")
    st.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    commands = {
        "list": cmd_list,
        "check": cmd_check,
        "questions": cmd_questions,
        "status": cmd_status,
    }
    try:
        return commands[args.cmd](args)
    except EpicError as e:
        print(f"epic: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
