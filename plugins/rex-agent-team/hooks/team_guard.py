#!/usr/bin/env python3
"""team_guard: the agent-team plugin's PreToolUse hook. It acts only inside a team run, a session
whose environment has TEAM_RUN (the launchers export it in every seat, the orchestrator's too).

There it refuses:
  - the Agent, Task and Workflow tools: the team is the network, so a seat starts no subagents;
  - AskUserQuestion in the orchestrator's seat: a menu that waits on the person stops every
    assignment, so the question goes on the board and the orchestrator keeps working;
  - a Bash command that starts a headless agent CLI (`claude -p`, `codex exec`, `cursor-agent -p`,
    `grok -p`, `gemini -p`, `pi -p`): the one local review per ticket runs through
    scripts/review.py, which this check lets pass. It reads the command line (shell_commands.py),
    so a script file that starts one is not seen;
  - a `git push` from a branch whose ticket is held by the defect-class stop (`board.py finding`),
    until the orchestrator records `board.py ruling <id> redesign`;
  - `gh pr merge` of a PR that did not pass `board ready` at the commit the command merges;
  - deleting a folder that is not in a git worktree or a ticket's $HOME/.cache/<ticket id>, a main checkout's
    included, or one only a variable names (one the same line surely sets, once, is read: `placed`); a forced
    push to main or master, or deleting it; writing over a disk; reading a private key;
  - searching the home folder, one above it or one right in it that is no repo, and, with `grep -r` or
    `find`, a checkout that has worktrees in it: every copy of every file is read, and the machine crawls;
  - everything a held seat could ship (scripts/holds.py): an edit, a commit, a push, a PR opened or
    merged, a ticket assigned. A seat is held until it has opened the skills for its ticket in this
    session, which this hook sees it do, and while the orchestrator or the person has it stopped.

What `board ran` or `board bg` runs is judged as if it were typed in its ticket's worktree, where board
runs it. Anything else, and anything outside a team run, passes. Every CLI a seat runs calls this hook;
calls.py reads the call and answers it. A board it cannot read lets the call pass: the board's own
commands still refuse the ticket.
"""

from __future__ import annotations

import argparse
import contextlib
import glob
import io
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterable, Iterator
from fnmatch import fnmatchcase
from itertools import takewhile
from pathlib import Path
from typing import Any

import calls
import board
import holds
import pg
from shell_commands import SETTERS, Scope, prefixed_commands, simple_commands, without_data

# calls.py names each CLI's subagent tool Agent; Codex's thread tools stay on with its subagents off
SUBAGENT_TOOLS = {
    "Agent", "Task", "Workflow",
    *(f"mcp__codex_tui__{t}" for t in ("create_thread", "fork_thread", "send_message_to_thread")),
}
EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit", "apply_patch"}
UNREADABLE = (board.BoardError, pg.PgError, OSError, ValueError)  # the board cannot be read
PRINT_FLAGS = {"-p", "--print"}
GROK_FLAGS = {*PRINT_FLAGS, "--single", "--prompt-file", "--prompt-json"}
# CLI -> the arguments that make it headless
HEADLESS = {
    "claude": PRINT_FLAGS,
    "cursor-agent": GROK_FLAGS,
    "grok": GROK_FLAGS,
    "gemini": PRINT_FLAGS,
    "agy": {*PRINT_FLAGS, "--prompt"},
    "pi": PRINT_FLAGS,
    "codex": {"exec", "e"},
}


# git's options, before its verb, that take a value
GIT_VALUES = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source")
GREPS, SEARCHES = {"grep", "egrep", "fgrep", "ugrep"}, {"rg", "ag", "fd"}  # with -r, and always
PATTERN = ("-e", "-f", "--regexp", "--file")  # their options that take what it looks for
# and those that take some other value (a count, a glob, a type), which differ: grep's -E and -T take none
VALUED = ("-m", "--max-count", "-A", "-B", "-C", "--context", "-d", "--include", "--exclude", "--exclude-dir")
RG_VALUED = (*VALUED, "-t", "--type", "-T", "--type-not", "-g", "--glob", "--iglob", "--max-depth", "-j",
             "--threads", "-M", "--max-columns", "-E", "--encoding", "--sort", "--sortr", "--type-add")  # fmt: skip
FD_VALUED = ("-C", "-e", "--extension", "-E", "--exclude", "-t", "--type", "-d", "--max-depth", "--min-depth",
             "--exact-depth", "-j", "--threads", "-S", "--size", "--changed-within", "--changed-before", "-c",
             "--color", "--base-directory", "--search-path", "--and", "-o", "--owner", "--format",
             "--max-results", "--batch-size", "--path-separator", "--ignore-file", "--max-buffer-time",
             "--changed-after", "--newer", "--older")  # fmt: skip
FD_EXEC = ("-x", "--exec", "-X", "--exec-batch")  # the command after them runs to its `;`
AG_VALUED = (*VALUED, "-G", "--file-search-regex", "--depth", "--ignore", "--ignore-dir")
# each search tool: its options that give what it looks for, and those that take some other value
SEARCH_OPTIONS = {"rg": (PATTERN, RG_VALUED), "fd": (("--search-path",), FD_VALUED), "ag": (("-g",), AG_VALUED)}
FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")
DISKS = tuple(f"/dev/{d}" for d in ("disk", "rdisk", "sd", "nvme", "vd", "hd", "xvd", "mmcblk", "mapper"))
# `gh pr merge`'s options that take a value
MERGE_VALUES = ("-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email")


def headless(text: str) -> str | None:
    """The headless agent CLI `text` would start, as typed; None when it starts none."""
    for w, _ in simple_commands(text):
        name = Path(w[0]).name
        flags = HEADLESS.get(name)
        if flags is None:
            continue
        args = w[1:]
        if "--help" in args and "--" not in args:  # prints its help and starts no agent
            continue
        if name == "codex":
            hit = "exec" in args or args[:1] == ["e"]  # an option may come before `exec`
        else:
            hit = any(a.split("=", 1)[0] in flags for a in args)
        if hit:
            return " ".join(w[:2])
    return None


def git(words: list[str]) -> tuple[list[str], list[str]]:
    """A git command line's words from its verb on, and the folders its `-C` options name."""
    rest, dirs = words[1:], []
    while rest and rest[0].startswith("-"):
        if rest[0] == "-C":
            dirs += rest[1:2]
        rest = rest[2:] if rest[0] in GIT_VALUES else rest[1:]
    return rest, dirs


def located(text: str, cwd: str) -> Iterator[tuple[list[str], Path]]:
    """Each command in `text` but `cd` and `pushd`, and the directory it runs in: `cwd`, moved by every
    one of those before it in the same shell (a subshell's `cd` ends with it). A `cd -` is not followed."""
    for w, at, _ in placed(text, cwd):
        yield w, at


VARIABLE = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})")
ASSIGNED = re.compile(r"[A-Za-z_]\w*=")


def filled(word: str, known: dict[str, str]) -> str:
    """`word` with each variable whose value is known in its place. One with a space in it stays: it may be
    a line for another shell (`board ran T1 'rm -rf $S'`), which has none of them."""
    return word if re.search(r"\s", word) else VARIABLE.sub(lambda m: known.get(m[1] or m[2], m[0]), word)


def once(text: str, name: str) -> bool:
    """Whether `text` sets the variable `name` in one place only, as `name=value` and no array."""
    return re.findall(rf"(?<![\w$]){name}(?:\[[^]]*\]|\+|:)?=\(?", text) == [f"{name}="]


def placed(text: str, cwd: str) -> Iterator[tuple[list[str], Path, str | None]]:
    """located's commands, each with the repo GH_REPO names for it (owner/name): set on the command,
    or earlier in its shell as a subshell's `cd` is. "" when the line sets none, None when what it sets
    cannot be known: a variable, a substitution, `unset`, or `env` with options. A variable is filled in
    where its value is known: `text` sets it in one place, that surely runs, to plain text with no space.
    What a file it sources sets is not looked at: `source .venv/bin/activate` stands between many a
    scratch folder's name and its cleanup."""
    here: dict[Scope, Path] = {(): Path(cwd)}
    told: dict[Scope, str | None] = {(): ""}
    known: dict[Scope, dict[str, str]] = {(): {}}
    commands, live = prefixed_commands(text), without_data(text)
    reset = {re.split(r"[=+\[]", a)[0] for w, *_ in commands if w and w[0] in SETTERS for a in w[1:]}
    for w, scope, before, sure in commands:
        for n in range(1, len(scope) + 1):  # a subshell starts where the shell around it is
            here.setdefault(scope[:n], here[scope[: n - 1]])
            told.setdefault(scope[:n], told[scope[: n - 1]])
            known.setdefault(scope[:n], {} if scope[n - 1] < 0 else {**known[scope[: n - 1]]})
        # `$(...)/x` stays unknown; any other substitution reads as nothing, as in what follows here
        w = [filled(a if a.startswith("$()/") else a.replace("$()", ""), known[scope]) for a in w]
        if not w and sure and all(n >= 0 for n in scope) and all(ASSIGNED.match(b) for b in before):
            for name, _, value in (b.partition("=") for b in before):
                value = filled(value, {"HOME": str(Path.home()), **known[scope]})
                if name not in reset and once(live, name) and not re.search(r"[\s$`\\]", value):
                    known[scope][name] = value
        name = Path(w[0]).name if w else ""
        given = [b.partition("=")[2] for b in before if b.startswith("GH_REPO=")]
        if not w and given:  # a shell variable: gh sees it only when GH_REPO was exported already
            told[scope] = gh_repo(given[-1]) if "GH_REPO" in os.environ else None
        elif name == "export" and (sets := [a.partition("=")[2] for a in w[1:] if a.startswith("GH_REPO=")]):
            told[scope] = gh_repo(sets[-1])
        elif name == "unset" and "GH_REPO" in w[1:]:
            told[scope] = None
        if not w:
            continue
        repo = gh_repo(given[-1]) if given else told[scope]
        if any(Path(b).name == "env" for b in before) and any(b.startswith("-") for b in before):
            repo = None  # `env -i` or `env -u GH_REPO`
        to = [a for a in w[1:] if a not in ("--", "-L", "-P")]
        if name not in ("cd", "pushd"):
            yield w, here[scope], repo
        elif not to:
            here[scope] = Path.home()
        elif to[0] != "-":
            here[scope] = place(to[0] or "$()", here[scope])  # a substitution's output is not known


def gh_repo(value: str) -> str | None:
    """owner/name of a GH_REPO value ([HOST/]OWNER/NAME), None for one that is not known as written."""
    repo = "/".join(value.lower().split("/")[-2:])
    return repo if board.REPO.match(repo) and not any(c in value for c in "$`") else None


def place(word: str, at: Path) -> Path:
    """The path a command's `word` names in the directory `at`, or the folder whose whole content it does."""
    for home in ("${HOME}", "$HOME"):
        word = word.replace(home, str(Path.home()))
    path = at / os.path.expanduser(word)
    known = "$" not in str(path)  # what `$X/..` is, only the shell knows
    if known and ".." in path.parts:  # out of where a link leads, not of where it is
        path = path.resolve()
    if path.name in ("*", ".*"):
        path = path.parent.resolve() if known else path.parent
    return path.resolve() if known and word.endswith("/") else path


def push_dirs(text: str, cwd: str) -> list[str]:
    """The directory each `git push` in `text` runs in, which its own `git -C` moves too."""
    out = []
    for w, at in located(text, cwd):
        rest, dirs = git(w) if Path(w[0]).name == "git" else ([], [])
        for d in dirs:
            at = place(d, at)
        if rest[:1] == ["push"]:
            out.append(str(at.resolve()))  # past a `$X/..`, so a push there is still judged
    return out


def secret(path: Path) -> bool:
    """Whether a file is a private key or the machine's own credentials."""
    home, real = Path.home().resolve(), path.resolve()
    key = real.parent == (home / ".ssh").resolve() and real.name.startswith("id_") and real.suffix != ".pub"
    held = (".ssh", ".aws", ".aws/credentials", ".claude/.env", ".claude/.credentials.json")  # a folder: all in it
    return key or real in ((home / f).resolve() for f in held)


def overwrites_main(args: list[str], at: Path) -> bool:
    """Whether `git push` with these arguments in `at` rewrites or deletes main or master."""
    short = "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))
    pruned = "--prune" in args  # deletes each remote branch with no local one
    forced = bool(set(short) & set("fd")) or pruned or any(a.startswith(("--force", "--delete", "--mirror")) for a in args)
    named = [a for a in args if not a.startswith("-")][1:]  # the first is the remote
    if forced and ({"--all", "--branches", "--mirror"} & set(args) or (pruned and not named)):
        return True  # with no refspec, a prune goes by the remote's configured ones
    refs = [r for r in named if forced or r.startswith(("+", ":"))]
    ends = {r.rpartition(":")[2].lstrip("+").removeprefix("refs/heads/") for r in refs}
    if ends & {"HEAD", "@"} or (forced and not named):
        ends |= current(at)
    return any(fnmatchcase(b, e) for e in ends for b in ("main", "master"))  # a pattern can take them in


def current(at: Path) -> set[str]:
    """The branch checked out in `at`, and the one a bare `git push` there goes to."""
    ask = ["for-each-ref", "--format=%(HEAD)%(refname:lstrip=2) %(push:lstrip=3)", "refs/heads"]
    r = subprocess.run(["git", "-C", str(at), *ask], capture_output=True, text=True, check=False)
    return {name for line in r.stdout.splitlines() if line.startswith("*") for name in line[1:].split()}


def deep(args: list[str]) -> bool:
    """Whether a command's options have it go through folders: -r or -R, before any `--`."""
    args = [*takewhile(lambda a: a != "--", args)]
    return any(a == "--recursive" or (a[:1] == "-" and a[1:2] != "-" and "r" in a.lower()) for a in args)


def starts(args: list[str]) -> list[str]:
    """The folders a `find` goes through."""
    args = [a for a in args if a not in ("-H", "-L", "-P", "--")]
    return list(takewhile(lambda a: not a.startswith(("-", "(", "!")), args)) or ["."]


def deleted(w: list[str]) -> list[str]:
    """What a command deletes whole folders of, as typed."""
    name, args = Path(w[0]).name, w[1:]
    if name == "rm" and deep(args):
        return [a for a in args if not a.startswith("-")]
    if name == "find" and ("-delete" in args or any(Path(a).name == "rm" for a in args)):
        return starts(args)
    if name == "git" and (words := git(w)[0])[:1] == ["clean"]:
        flags = [a.replace("--dry-run", "-n") for a in words if a.startswith("-")]
        dry = "n" in "".join(flags) and all(set(a[1:]) <= set("dfinqxX") for a in flags)  # none takes a value
        return [] if dry else [os.path.join(".", *git(w)[1], "")]  # each -C from the last, through a link
    return []


def only_found(w: list[str]) -> bool:
    """Whether a `find` deletes nothing but what it found: by `-delete`, or by an `-exec rm` that names `{}` alone.
    One that follows links finds what is outside its folders too."""
    runs = [[*takewhile(lambda a: a not in (";", "+"), w[i + 1 :])] for i, a in enumerate(w) if a in FIND_EXEC]
    named = [[a for a in r[1:] if not a.startswith("-")] for r in runs if r[:1] == ["rm"]]
    return bool(runs or "-delete" in w) and named == [["{}"]] * len(runs) and not {"-L", "-follow"} & set(w)


def in_worktree(path: Path) -> bool:
    """Whether `path` is a git worktree or something in one. A main checkout is none: its `.git` is a folder."""
    real = path.parent.resolve() / path.name
    marks = (p / ".git" for p in (real, *real.parents))
    mark = next((m for m in marks if m.exists()), None)
    return mark is not None and mark.is_file() and real != mark


TREES = (".worktrees", ".claude/worktrees")  # where a checkout keeps its worktrees


def braces(word: str) -> list[str]:
    """`word` with each `{a,b}` in it written out, as the shell does before it looks at any file."""
    if not (m := re.search(r"(?<!\$)\{([^{}]*,[^{}]*)\}", word)):
        return [word]
    return [b for part in m[1].split(",") for b in braces(word[: m.start()] + part + word[m.end() :])]


def spot(word: str, at: Path) -> list[Path]:
    """The folders a search of `word` in `at` takes in. Each of `{a,b}`, and a part such as `docker*`, is what the
    shell fills it in with. Of any other glob, one in the home folder or above, or one that takes in a worktree
    folder or several worktrees, it is the folder above, all of which it may take in. From a variable on, it is not
    known. The quotes are gone by here, so a glob in quotes counts as one."""
    path = place(word, at)
    i = next((i for i, part in enumerate(path.parts) if any(c in part for c in "$*?[{")), None)
    if i is None or "$" in path.parts[i]:
        return [path]
    above, part, rest = Path(*path.parts[:i]).resolve(), path.parts[i], path.parts[i + 1 :]
    if Path.home().resolve().is_relative_to(above):
        return [above]
    if (each := braces(word)) != [word]:  # the same as naming each folder, which may be in several worktrees
        return [p for b in each for p in spot(b, at)]
    if part[0] in "*?" or re.search(r"[\[{]|\*\*", part) or any(c in p for p in rest for c in "$*?[{"):
        return [above]
    named = glob.glob(part, root_dir=above)
    several = len(named) > 1 and any(above.match(d) for d in TREES)
    return [above] if several or {".worktrees", ".claude"} & {*named} else [above.joinpath(n, *rest) for n in named]


def searched(w: list[str], at: Path) -> list[Path]:
    """The folders a command searches all of."""
    name, args = Path(w[0]).name, w[1:]
    if name == "find":
        return [] if "-maxdepth" in args else [p for a in starts(args) if a for p in spot(a, at)]  # "": a `$(...)`
    if not (name in SEARCHES or (name in GREPS and deep(args))):
        return []
    if name == "fd":
        return fd_searched(args, at)
    given, valued = SEARCH_OPTIONS.get(name, (PATTERN, VALUED))
    takes = (*given, *valued)
    words, i, ended, has_pattern = [], 0, False, False
    while i < len(args):
        a = args[i]
        if ended or a == "-" or not a.startswith("-"):
            words.append(a)
        elif a == "--":
            ended = True
        elif a.startswith("--"):
            opt = a.partition("=")[0]
            has_pattern = has_pattern or opt in given or opt == "--files"
            if "=" not in a and opt in takes:
                i += 1
        else:
            for k, c in enumerate(a[1:], 2):
                opt = f"-{c}"
                has_pattern = has_pattern or opt in given
                if opt in takes:
                    i += 0 if a[k:] else 1
                    break
        i += 1
    if not has_pattern:
        words = words[1:]  # the first is what it looks for
    return [p for a in words if a for p in spot(a, at) if p.exists()] if words else [at]


def fd_searched(args: list[str], at: Path) -> list[Path]:
    """The folders an fd command searches: read left to right as fd does, each option taking its value
    first, so a value is never taken for an option or for `--`. It searches from its last
    --base-directory, and only in each --search-path when it has one, else in each path after what it
    looks for."""
    bases, paths, words, i, ended = [], [], [], 0, False
    while i < len(args):
        a = args[i]
        if ended or a == "-" or not a.startswith("-"):
            words.append(a)
        elif a == "--":
            ended = True
        elif a in FD_EXEC:
            i = args.index(";", i + 1) if ";" in args[i + 1 :] else len(args)
        elif a.startswith("--") and "=" in a:
            option, _, value = a.partition("=")
            bases += [value] if option == "--base-directory" else []
            paths += [value] if option == "--search-path" else []
        elif a.startswith("--"):
            if a in FD_VALUED:
                value = args[i + 1] if i + 1 < len(args) else ""
                bases += [value] if a == "--base-directory" else []
                paths += [value] if a == "--search-path" else []
                i += 1
        else:  # short flags, left to right: the first that takes a value takes the rest (-tf), else the next word
            for k, c in enumerate(a[1:], 2):
                if f"-{c}" in FD_VALUED:
                    value = a[k:] or (args[i + 1] if i + 1 < len(args) else "")
                    bases += [value] if c == "C" else []
                    i += 0 if a[k:] else 1
                    break
        i += 1
    if bases:
        at = next(iter(spot(bases[-1], at)), at)
    if paths:
        return [p for a in paths for p in spot(a, at)]
    return [p for a in words[1:] if a for p in spot(a, at) if p.exists()] if words[1:] else [at]


def left_out(args: list[str]) -> set[str]:
    """The names of the folders a grep leaves out."""
    return {a.partition("=")[2] if "=" in a else b for a, b in zip(args, [*args[1:], ""]) if a.startswith("--exclude-dir")}


def too_wide(path: Path, copies: bool, out: Iterable[str] = ()) -> bool:
    """Whether a search of all of `path` takes in far more than a repo; with `copies`, one that reads the
    worktrees in a checkout too, but for the folders named in `out`. One whose name holds a variable is not
    known, so it is not called that."""
    if "$" in str(path):
        return False
    home, path = Path.home().resolve(), path.resolve()
    if home.is_relative_to(path) or (
        path.parent == home and path != home / ".lane-unpushed" and path.is_dir() and not (path / ".git").exists()
    ):
        return True
    return copies and any(((path / d).is_dir() and not {*out} & {*Path(d).parts}) or path.match(d) for d in TREES)


DELETABLE = "Only a git worktree or a ticket's scratch, $HOME/.cache/<ticket id> or inside it, may be deleted."


def scratch(path: Path, run: str | None) -> bool:
    """Whether `path` is a ticket's scratch folder, $HOME/.cache/<ticket id>, or inside one: on a Mac
    the rest of $HOME/.cache is the user's own caches."""
    first = under_cache(path)
    return bool(first) and first in tickets_of(run)  # ids match exactly, as on the board


def under_cache(path: Path) -> str | None:
    """The first part of `path` below $HOME/.cache or a writable LANE_MOUNTS `<mount>/.cache`,
    or None when it is not below any of them."""
    resolved = path.resolve()
    roots = [Path.home() / ".cache"]
    for entry in os.environ.get("LANE_MOUNTS", "").split():
        mount, _, opts = entry.partition(":")
        if mount and "ro" not in opts.split(",") and Path(mount).is_absolute():
            roots.append(Path(mount) / ".cache")
    for root in roots:
        try:
            parts = resolved.relative_to(root.resolve()).parts
        except ValueError:
            continue
        if parts:
            return parts[0]
    return None


def tickets_of(run: str | None) -> dict[str, Any]:
    """The run's tickets; none when there is no run, or a board it cannot read (the delete is refused, nothing else)."""
    if not run:
        return {}
    try:
        return board.fold(board.read_events(Path(run))[0])
    except UNREADABLE:
        return {}


def scratch_hint(path: Path, run: str | None) -> str:
    """For a path below $HOME/.cache whose first part is a ticket id in another case, the folder to use."""
    first = under_cache(path) or ""
    same = [t for t in tickets_of(run) if t.lower() == first.lower() and t != first]
    return f" The scratch for this ticket is $HOME/.cache/{same[0]} (exact case)." if same else ""


def never(text: str, cwd: str, run: str | None = None) -> str | None:
    """Why no seat may run a command line; None when one may."""
    for w, at in located(text, cwd):
        name, args = Path(w[0]).name, w[1:]
        for word in deleted(w):
            path = place(word, at)
            if not word or "$" in str(path):
                return f"deleting a folder only a variable names is refused in a team run: type its literal path. {DELETABLE}"
            if scratch(path, run) and (name != "find" or only_found(w)):  # find -exec rm can name a target of its own
                continue
            if not in_worktree(path):
                return f"deleting {path} is refused in a team run. {DELETABLE}{scratch_hint(path, run)} Leave it"
        for path in searched(w, at):
            if too_wide(path, name not in SEARCHES, left_out(args) if name in GREPS else ()):
                hint = "" if too_wide(path, False) else ", or use `rg` or `git grep`, which skip the worktrees"
                return f"searching all of {path} is refused in a team run. Search your worktree, or a folder you name{hint}"
        if name == "git" and (words := git(w)[0])[:1] == ["push"]:
            repo = at
            for d in git(w)[1]:
                repo = place(d, repo)
            if overwrites_main(words[1:], repo.resolve()):
                return "a forced push to the main branch is refused in a team run"
        onto = [a.removeprefix("of=") for a in args if name in (">", "tee") or a.startswith("of=")]
        if name == "cp":  # where it writes: the last word, or its target folder
            to = [a for a in args if not a.startswith("-")][-1:]
            onto = [v for b, a in zip(["", *args], args) for v in [a.partition("=")[2] if "=" in a else a]
                    if b in ("-t", "--target-directory") or a.startswith("--target-directory=")] or to
        if name.startswith("mkfs") or any(a.startswith(DISKS) for a in onto):
            return "writing over a disk is refused in a team run"
        if name not in ("ls", "stat", "ssh", "ssh-add", "ssh-keygen"):
            keyed = name in ("scp", "sftp")  # its `-i` names a key it signs in with
            for before, a in zip(["", *args], args):
                a = a.partition("=")[2] if a.startswith("--") else a  # --file=VALUE
                if a and not a.startswith("-") and not (keyed and before == "-i") and secret(place(a, at)):
                    return f"reading {place(a, at)} is refused in a team run"
    return None


def no_repo(words: list[str]) -> list[str]:
    """A gh command's words without the repo it names, which may stand before its verb."""
    out, rest = [], list(words)
    while rest:
        word = rest.pop(0)
        if word in ("-R", "--repo"):
            rest = rest[1:]
        elif not word.startswith(("-R", "--repo=")):
            out.append(word)
    return out


def ships(text: str) -> bool:
    """Whether a command line commits, pushes, opens or merges a PR, or assigns a ticket."""
    for w, _ in simple_commands(text):
        name, rest = Path(w[0]).name, w[1:]
        if name == "git" and git(w)[0][:1] in (["commit"], ["push"]):
            return True
        if name == "gh" and no_repo(rest)[:2] in (["pr", "create"], ["pr", "merge"]):
            return True
        if any(Path(x).name in ("team", "team.py") for x in w[:2]) and "assign" in rest:  # or python3 team.py
            return True
    return False


def saw(run: Path, seat: str, session: str, skills: list[str]) -> None:
    """Record the skills `seat` just opened, once a session each. On Postgres one insert is atomic, so it
    waits for no board lock: 139 of 1,029 reads were lost waiting for it (2026-12-22). A read recorded
    twice counts once (holds.unread). A file's long row is written in pieces, so there the lock stays."""
    st = board.store.store_for(run)
    with board.locked(run) if st.writes_views else contextlib.nullcontext():
        new = holds.unread(board.read_events(run)[0], seat, session, skills)
        rows = [
            board.event(seat, "read", board.NO_TICKET, skill=s, session=session, text=f"read {s}")
            for s in new
        ]
        if rows:
            st.append_events(rows)


def held(run: Path, seat: str, session: str) -> str | None:
    """Why `seat` may ship nothing now; None when it may."""
    events = board.read_events(run)[0]
    left = holds.unread(events, seat, session, board.wanted_skills(board.fold(events), seat))
    files = ", ".join(f"{s}/SKILL.md" for s in left)
    broke = None
    if left:
        broke = f"read these in full, under {board.roles.SKILLS}, then carry on: {files}. {holds.HOW_A_READ_COUNTS}"
    try:
        board.rule(run, seat, "skills", broke, events=events)
    except board.Refused as e:
        return str(e)
    stop = board.holds_now(run, events).get(seat, {}).get("stop")
    if stop is None:
        return None
    who = board.human.name() if seat == "orchestrator" else "the orchestrator"
    return f"{stop.get('text')} (stopped by {stop['by']}; {who} ends it with `board release {seat}`)."


def named_repo(words: list[str]) -> str | None:
    """owner/name of the repo a gh command's words name with -R or --repo, or None."""
    found = None
    for before, word in zip(["", *words], words):
        if before in ("-R", "--repo"):
            found = word
        elif word.startswith("--repo="):
            found = word.partition("=")[2]
        elif word.startswith("-R") and word != "-R":
            found = word[2:]
    return "/".join(found.lower().split("/")[-2:]) if found else None  # past a HOST/


def repo_at(folder: Path) -> str | None:
    """owner/name of the repo gh takes in `folder` ($GH_REPO, else the folder's remote), or None."""
    argv = ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=folder, timeout=20)
    except (OSError, subprocess.SubprocessError):  # a folder that is not there, say
        return None
    out = r.stdout.strip().lower()
    return out if r.returncode == 0 and board.REPO.match(out) else None


def merges(text: str, cwd: str) -> list[tuple[str, str, str | None, Path]]:
    """The PR number, the commit and the repo of each `gh pr merge` in `text`, with the folder it runs
    in: "" for a number or commit it does not name. The repo is its PR's URL's, else its --repo's, else
    GH_REPO's (placed): "" when nothing names one, so it is the folder's, None when it cannot be known."""
    out = []
    for w, at, told in placed(text, cwd):
        words = no_repo(w[1:])
        if Path(w[0]).name != "gh" or words[:2] != ["pr", "merge"]:
            continue
        pr, head, repo, rest = "", "", named_repo(w[1:]) or told, words[2:]
        while rest:
            word = rest.pop(0)
            if word == "--match-head-commit":
                head = rest.pop(0) if rest else ""
            elif word.startswith("--match-head-commit="):
                head = word.partition("=")[2]
            elif word in MERGE_VALUES:
                rest = rest[1:]
            elif not word.startswith("-"):
                pr = word.rstrip("/").rpartition("/")[2]
                if "/pull/" in word:  # a PR's URL names its repo
                    repo = "/".join(word.lower().partition("/pull/")[0].split("/")[-2:])
        out.append((pr, head, repo, at))
    return out


def not_ready(run: Path, text: str, cwd: str) -> str | None:
    """Why a merge in `text`, run in `cwd`, is refused; None when there is none, or it passed."""
    for pr, head, repo, at in merges(text, cwd):
        if repo == "":  # named nowhere on the line: the folder's
            repo = repo_at(at.resolve()) if pr.isdigit() else None
        if not pr.isdigit() or not board.was_ready(board.read_events(run)[0], pr, head, repo):
            n = pr if pr.isdigit() else "<n>"
            if pr.isdigit() and not repo:
                return f"merge refused: gh cannot tell here which repo PR {n} is in. Name it: `gh pr merge {n} --repo OWNER/NAME ...`"
            of = f" of {repo}" if repo else ""
            return (
                f"merge refused: PR {n}{of} has not passed `board ready` at {head or 'a commit you name'}. Run `board ready "
                f"{n}{f' --repo {repo}' if repo else ''}`, then `gh pr merge {n} --squash --match-head-commit <the head it prints>`."
                " Run them as two separate commands: the hook judges the whole line before any of it runs."
            )
    return None


def stopped_branch(run: Path, cwd: str) -> str | None:
    """The board's refusal when the branch checked out in `cwd` belongs to a stopped ticket."""
    r = subprocess.run(
        ["git", "-C", cwd, "symbolic-ref", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    branch = r.stdout.strip()
    if r.returncode != 0 or not branch:
        return None
    for t in board.tickets_now(run).values():
        if t["branch"] == branch and t["stop"]:
            return board.stopped(t)
    return None


def board_args(cmd: list[str]) -> argparse.Namespace | None:
    """What a board, board.py or `python board.py` command says, read by board's own parser; None when it is
    no board command, or one board refuses."""
    name = Path(cmd[0]).name
    at = 1 if name in ("board", "board.py") else 0
    if name.startswith("python"):
        at = next((i + 1 for i, w in enumerate(cmd[1:], 1) if Path(w).name == "board.py"), 0)
    if not at:
        return None
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return board.build_parser().parse_args(cmd[at:])
    except SystemExit:
        return None


def board_runs(cmd: list[str], run: str, cwd: str | None = None) -> list[tuple[str, str, str]]:
    """The run, ticket and shell line of a `board ran` or `board bg` command (board, board.py, or a
    python running board.py), read by board's own parser, so it reads them as board will from `cwd`,
    the folder the command is typed in. A trailing --run/--seat is read both ways, as board's and as
    the command's own: the hook cannot see every seat or run board will (a `TEAM_SEAT=` before it)."""
    a = board_args(cmd)
    if not a or a.cmd not in ("ran", "bg"):
        return []
    out = []
    for in_effect in ((a.run or run, a.seat or os.environ.get("TEAM_SEAT")), (None, None)):  # (None, None) lifts them all
        command, found = board.own_flags(a.command, *in_effect, cwd)
        words = command[1:] if command[:1] == ["--"] else command  # what board runs, its own --run/--seat lifted off
        given = a.run or found.get("run")
        given = given if given and not set("$`") & set(given) else run  # `--run "$TEAM_RUN"` is this run
        if words and (got := (given, a.id, words[0] if len(words) == 1 else shlex.join(words))) not in out:
            out.append(got)
    return out


def judged(text: str, cwd: str, run: str) -> list[tuple[str, str]]:
    """`text` with the folder it runs in, then each line a `board ran` or `board bg` in it runs, with
    the folder board runs that in: its ticket's worktree or scratch, there yet or not (the caller's when the
    board cannot say)."""
    out = [(text, cwd)]
    for outer, at in out:  # grows as it goes: a `board ran` inside what one runs is read too
        typed = list(located(outer, at))
        for n, (w, here) in enumerate(typed):  # a `cd` before it moves where a relative --run is from
            for in_run, tid, line in board_runs(w, run, here):
                try:
                    t = board.tickets_now((here / os.path.expanduser(in_run)).resolve()).get(tid)
                except UNREADABLE:
                    t = None
                for words, its in typed[:n] if t else ():  # a `board note --worktree` before it moves the ticket first
                    a = board_args(words)
                    if a and a.cmd == "note" and a.id == tid and a.worktree:
                        moved = str(place(a.worktree, its))
                        unknown = [str(here)] if set("$`") & set(moved) else []  # `--worktree "$PWD"` is where it is typed
                        out += [got for folder in (moved, *unknown) if (got := (line, folder)) not in out]
                folder = board.run_dir(t) if t else None
                if t and not folder and not t["worktree"]:  # `board bg` makes the scratch and runs there
                    folder = str(board.scratch_dir(tid))
                if (got := (line, folder or at)) not in out:  # board refuses a ticket with none
                    out.append(got)
    return out


def main() -> int:
    call = calls.read()
    if call is None:
        return 0
    run, tool, session = os.environ["TEAM_RUN"], call.tool, call.session
    if tool in SUBAGENT_TOOLS:
        return calls.deny(
            call,
            f"{tool} is off in a team run: the team is the network. Hand the work to a seat "
            "through the orchestrator, or do it in this session.",
        )
    if tool == "AskUserQuestion" and os.environ.get("TEAM_SEAT") == "orchestrator":
        return calls.deny(call, "put it on the board: board block --human, then keep working")
    text = str(call.given.get("command") or "") if tool == "Bash" else ""
    lines = judged(text, call.cwd, run)  # each is judged as if typed where it runs
    why = next((w for t, at in lines if (w := never(t, at, run))), None)
    if tool in EDIT_TOOLS or tool == "Read":
        path = place(str(call.given.get("file_path") or ""), Path(call.cwd))
        why = f"opening {path} is refused in a team run" if secret(path) else None
    if tool in ("Grep", "Glob"):
        path = place(str(call.given.get("path") or call.given.get("file_path") or "."), Path(call.cwd))
        why = f"searching all of {path} is refused in a team run. Search your worktree" if too_wide(path, False) else None
        why = f"opening {path} is refused in a team run" if secret(path) else why
    if why:
        who = board.human.name()
        kept = why.startswith("deleting")  # no code reads a yes to a delete: a seat worked around one (2026-12-24)
        end = f"A yes does not lift this: {who} can delete it in a shell of their own." if kept else f"If the work needs it, ask {who}."
        return calls.deny(call, f"{why.rstrip('.')}. {end}")
    seat = os.environ.get("TEAM_SEAT")
    os.environ.setdefault("BOARD_LOCK_WAIT", "10")  # inside the hook's own time limit
    if seat:
        try:
            skills = holds.opened(tool, call.given, call.cwd, located) if tool in ("Read", "Skill", "Bash") else []
            if skills:
                saw(Path(run), seat, session, skills)
            why = None
            if tool in EDIT_TOOLS or any(ships(t) for t, _ in lines):
                why = held(Path(run), seat, session)
        except UNREADABLE:
            why = None
        if why:
            return calls.deny(call, f"you are held: {why} This call did not run. Repeat it once the hold is gone.")
    if tool != "Bash":
        return 0
    cli = next((c for t, _ in lines if (c := headless(t))), None)
    if cli:
        return calls.deny(
            call,
            f"`{cli}` starts a headless agent, which a team run does not use. The one local "
            "review per ticket is `python3 <plugin>/scripts/review.py <ticket>`. To test that CLI as the product "
            "itself, ask the orchestrator to approve an interactive session in your own tmux.",
        )
    why = None
    try:
        for t, at in lines:
            why = why or not_ready(Path(run), t, at)
            for where in push_dirs(t, at):
                held_by = stopped_branch(Path(run), where)
                why = why or (f"push refused: {held_by}" if held_by else None)
    except UNREADABLE:  # what it refused before that still is
        pass
    return calls.deny(call, why) if why else 0


if __name__ == "__main__":
    sys.exit(main())
