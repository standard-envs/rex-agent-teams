"""shell_commands: the simple commands a Bash command line runs, read in one pass.

Quoted text, comments, redirections, arithmetic and here-document bodies are not commands, except that
a file redirected from or to is one of its own: `<` or `>`, and the file. What is inside `$(...)`, backticks, `<(...)` or a subshell is, and so is text the line hands to a shell:
`bash -c '...'`, `eval '...'`, a here-document or a here-string. A wrapper (`env`, `timeout 60`,
`xargs`) is read as the command it starts, and so is what follows `rex ... --`.

Nothing is expanded or run: a variable stays as written, and a substitution's output reads as "", or as
`$()` in prefixed_commands, whose caller has to know where one was. So a script file's contents, a
variable's value and what a pipe feeds a shell are not seen.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from itertools import count, takewhile
from pathlib import Path

# the subshells a command runs in, outermost first; () is the shell itself. A negative one is a shell of its
# own (`bash -c`, a here-document it runs), which has none of the variables set around it
Scope = tuple[int, ...]
Command = tuple[list[str], Scope]
Read = tuple[list[str], Scope, bool]  # and whether it surely runs, in the shell itself: see Reader.commands

SHELLS = {"bash", "dash", "sh", "zsh"}
KEYWORDS = {"!", "{", "if", "then", "elif", "else", "while", "until", "do"}
OPENS, CLOSES = {"{", "if", "while", "until", "for", "select", "case", "function"}, {"}", "fi", "done", "esac"}
# a command that starts the command in its arguments -> its options that take a value
WRAPPERS: dict[str, set[str]] = {
    "builtin": set(),
    "caffeinate": {"-t", "-w"},
    "command": set(),
    "env": {"-u", "--unset", "-C", "--chdir"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "nohup": set(),
    "rtk": set(),  # a LANE_RTK seat's commands, as rtk rewrites them: `git push` runs as `rtk git push`
    "setsid": set(),
    "stdbuf": {"-i", "-o", "-e"},
    "sudo": {"-u", "--user", "-g", "--group", "-D", "--chdir"},
    "time": {"-f", "-o"},
    "timeout": {"-k", "--kill-after", "-s", "--signal"},
    "xargs": {"-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s"},
}
# commands that set the variables they name, besides a plain assignment
SETTERS = {"for", "select", "read", "unset", "export", "declare", "typeset", "local", "readonly", "mapfile", "readarray",
           "printf", "getopts"}  # fmt: skip
WORD_ENDS = " \t\n;|&<>()"
REDIRECT = re.compile(r"<<<|<<-?|&>>?|>>|[<>]&|<>|>\||[<>]")
BACKTICKS = re.compile(r"`((?:\\.|[^`\\])*)`?", re.DOTALL)
OPERATOR = re.compile(r"&&|\|\||\|&|;;&?|;&|[;|&)]")
ANSI_QUOTED = re.compile(r"\$'((?:\\.|[^'\\])*)'?", re.DOTALL)


def simple_commands(text: str) -> list[Command]:
    """Each simple command in `text` as (words, scope), in the order the shell starts them, with
    leading assignments, wrappers and keywords dropped."""
    return [(cmd, at) for cmd, at, _, _ in followed(text, (), count()) if cmd]


def prefixed_commands(text: str) -> list[tuple[list[str], Scope, list[str], bool]]:
    """simple_commands with the words each dropped (its assignments, wrappers and keywords) and whether it
    surely runs, and a line of assignments alone as a command of no words. A substitution reads as `$()`."""
    return list(followed(text, (), count(), "$()"))


def without_data(text: str) -> str:
    """`text` without the here-document bodies that are only data to the command they feed. With a command
    in it that sets_unnamed, none is sure to be: a body may hold the name and the value."""
    reader = Reader(text, [], count(), "$()")
    reader.commands(())
    if any(sets_unnamed(program(w)) for w, _, _ in reader.out):
        return text
    for start, stop in reversed(reader.data):
        text = text[:start] + text[stop:]
    return text


def sets_unnamed(cmd: list[str]) -> bool:
    """Whether `cmd` may set a variable the line does not name: it runs text from elsewhere, or the name it
    sets is itself a variable or a substitution."""
    name, args = (cmd or [""])[0], cmd[1:]
    if name in ("for", "select") or (name == "printf" and not any(a.startswith("-v") for a in args[:1])):
        return False  # a loop's variable is always written out, and printf sets one only with -v
    return name in ("source", ".", "eval") or (name in SETTERS and any("$" in a for a in args))


def followed(
    text: str, scope: Scope, ids: Iterator[int], unknown: str = "", typed: bool = True
) -> Iterator[tuple[list[str], Scope, list[str], bool]]:
    """The commands of `text`, each followed by those in the text it hands to a shell, which the shell around
    it may have filled in first: those are not `typed`, and none of them is sure."""
    read: list[Read] = []
    Reader(text, read, ids, unknown).commands(scope)
    for words, at, sure in read:
        cmd = program(words)
        yield cmd, at, words[: len(words) - len(cmd)], sure and typed
        if not cmd:
            continue
        if cmd[0] == "eval":  # in this same shell
            yield from followed(" ".join(cmd[1:]), at, ids, unknown, False)
        elif Path(cmd[0]).name == "rex" and "--" in cmd:  # a command for another pane, or its text
            rest = cmd[cmd.index("--") + 1 :]
            text = rest[0] if len(rest) == 1 else shlex.join(rest)
            yield from followed(text, (*at, ~next(ids)), ids, unknown, False)
        elif Path(cmd[0]).name in SHELLS:
            flags, rest = shell_args(cmd[1:])
            if "c" in flags and rest:
                yield from followed(rest[0], (*at, ~next(ids)), ids, unknown, False)


def program(words: list[str]) -> list[str]:
    """`words` from the command they run: past assignments, keywords and wrappers."""
    i, rtk = 0, False
    while i < len(words):
        word = words[i]
        valued = WRAPPERS.get(name := Path(word).name)
        if valued is not None:
            rtk = name == "rtk"  # the wrapper just before the command
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in valued else 1
            i += name == "timeout"  # its duration
        elif word in KEYWORDS or ("=" in word and not word.startswith("-")):
            i += 1
        else:
            break
    if rtk and words[i : i + 1] == ["read"]:
        return ["cat", *words[i + 1 :]]  # rtk's form of cat; the shell's own `read` reads no file
    return words[i:]


def shell_args(args: list[str]) -> tuple[str, list[str]]:
    """A shell's arguments as its one-letter flags and what follows its options."""
    flags, i = "", 0
    while i < len(args) and args[i][:1] in ("-", "+") and args[i] not in ("-", "--"):
        long = args[i].startswith("--")
        flags += "" if long else args[i][1:]
        valued = args[i] in ("--rcfile", "--init-file") if long else args[i][-1] in "oO"
        i += 2 if valued else 1
    return flags, args[i + (args[i : i + 1] in (["-"], ["--"])) :]


def reads_input(words: list[str]) -> bool:
    """Whether `words` start a shell that runs what is on its standard input."""
    cmd = program(words)
    if not cmd or Path(cmd[0]).name not in SHELLS:
        return False
    flags, rest = shell_args(cmd[1:])
    return "c" not in flags and ("s" in flags or not rest)


class Reader:
    def __init__(self, text: str, out: list[Read], ids: Iterator[int], unknown: str = "") -> None:
        self.text, self.out, self.ids = text, out, ids
        self.unknown = unknown  # what a command substitution reads as
        self.i = 0
        # here-documents whose bodies start at the next newline: delimiter, whether it was quoted,
        # whether leading tabs go, and the command they feed
        self.docs: list[tuple[str, bool, bool, list[str]]] = []
        self.data: list[tuple[int, int]] = []  # where the bodies stand that no shell reads: see without_data

    def at(self, s: str) -> bool:
        return self.text.startswith(s, self.i)

    def sub(self, scope: Scope) -> Scope:
        return (*scope, next(self.ids))

    def commands(self, scope: Scope, closer: str = "") -> None:
        """Read commands up to `closer`, or to the end of the text. One surely runs, in this shell, when it is
        first or follows only `;` or a newline, is in no `if`, loop, `case` or function, and is not piped
        or put in the background, which `&` does to its whole list: `a && b &`."""
        words: list[str] = []
        before, depth = "", 0  # the operators since the last command, and the compound commands around this one
        begun = len(self.out)  # where the list being read starts

        def end() -> None:
            nonlocal words, before, depth
            if words:
                alone = not self.text.startswith(("|", "&"), self.i) or self.text.startswith(("||", "&&"), self.i)
                self.out.append((words, scope, alone and not depth and not set(before) & set("|&")))
                lead = [*takewhile(KEYWORDS.__contains__, words)]
                first = words[len(lead) : len(lead) + 1]
                depth += sum(w in OPENS for w in lead + first) - bool(CLOSES & set(first))
                depth = depth if depth >= 0 else len(self.text)  # an end with no start: nothing after it is sure
                before = ""
            words = []

        while self.i < len(self.text):
            c = self.text[self.i]
            if c == closer:
                self.i += 1
                break
            if self.at("\\\n"):  # a continued line
                self.i += 2
            elif c in " \t":
                self.i += 1
            elif c == "\n":
                end()
                if not depth and not set(before) & set("|&"):  # else the list goes on
                    begun = len(self.out)
                self.i += 1
                self.bodies(scope)
            elif c == "#":  # a word's own `#` was read with the word, so this starts a comment
                stop = self.text.find("\n", self.i)
                self.i = stop if stop >= 0 else len(self.text)
            elif self.at("<(") or self.at(">("):
                self.i += 2
                self.commands(self.sub(scope), ")")
            elif c in "<>" or self.at("&>"):
                self.redirect(words, scope)
            elif self.at("(("):
                self.i += 2
                self.arithmetic(scope)
            elif c == "(":
                end()
                self.i += 1
                self.commands(self.sub(scope), ")")
                before = ""
            elif m := OPERATOR.match(self.text, self.i):
                end()
                if m[0] == "&" and not depth:
                    self.out[begun:] = [(w, at, False) for w, at, _ in self.out[begun:]]
                if m[0] in ("&", ";") and not depth:
                    begun = len(self.out)
                before += m[0]
                self.i = m.end()
            else:
                word = self.word(scope)
                if word.endswith("=") and self.at("("):  # an array: its items are not commands
                    self.i += 1
                    n, inner = len(self.out), self.sub(scope)
                    self.commands(inner, ")")
                    self.out[n:] = [e for e in self.out[n:] if e[1] != inner]
                if not (word.isdigit() and self.text[self.i : self.i + 1] in ("<", ">")):
                    words.append(word)  # else the file descriptor of a redirection
        end()

    def word(self, scope: Scope) -> str:
        got: list[str] = []
        while self.i < len(self.text) and self.text[self.i] not in WORD_ENDS:
            c = self.text[self.i]
            if c == "\\":
                got.append(self.text[self.i + 1 : self.i + 2].replace("\n", ""))
                self.i += 2
            elif c == "'":
                stop = self.text.find("'", self.i + 1)
                stop = stop if stop >= 0 else len(self.text)
                got.append(self.text[self.i + 1 : stop])
                self.i = stop + 1
            elif c == '"':
                self.i += 1
                got.append(self.quoted(scope, '"'))
            elif m := ANSI_QUOTED.match(self.text, self.i):
                got.append(m[1])
                self.i = m.end()
            else:
                got.append(self.char(scope))
        return "".join(got)

    def quoted(self, scope: Scope, closer: str) -> str:
        """Text up to `closer` in which only substitutions are live: inside double quotes or
        `${...}`, or with no `closer` a here-document's body."""
        got: list[str] = []
        while self.i < len(self.text) and self.text[self.i] != closer:
            if self.text[self.i] == "\\":
                got.append(self.text[self.i + 1 : self.i + 2].replace("\n", ""))
                self.i += 2
            else:
                got.append(self.char(scope))
        self.i += 1
        return "".join(got)

    def char(self, scope: Scope) -> str:
        """The next character, or the whole expansion that starts here."""
        if self.at("$(("):
            self.i += 3
            self.arithmetic(scope)
        elif self.at("$("):
            self.i += 2
            self.commands(self.sub(scope), ")")
        elif m := BACKTICKS.match(self.text, self.i):
            self.i = m.end()
            inner = re.sub(r"\\([`\\$])", r"\1", m[1])
            Reader(inner, self.out, self.ids, self.unknown).commands(self.sub(scope))
        elif self.at("${"):
            self.i += 2
            return "${" + self.quoted(scope, "}") + "}"
        else:
            self.i += 1
            return self.text[self.i - 1]
        return self.unknown

    def arithmetic(self, scope: Scope) -> None:
        depth = 2
        while self.i < len(self.text) and depth:
            c = self.char(scope)
            depth += (c == "(") - (c == ")")

    def redirect(self, words: list[str], scope: Scope) -> None:
        m = REDIRECT.match(self.text, self.i)
        assert m
        self.i = m.end()
        while self.text[self.i : self.i + 1] in (" ", "\t"):
            self.i += 1
        start = self.i
        target = self.word(scope)
        raw = self.text[start : self.i]
        if m[0] in ("<<", "<<-") and raw:
            literal = any(q in raw for q in "'\"\\")
            self.docs.append((target, literal, m[0] == "<<-", words))
        elif target and m[0] != "<<<" and not (m[0] in ("<&", ">&") and (target.isdigit() or target == "-")):
            # `<>` opens its file to write as well as read
            self.out.append(([">" if m[0] == "<>" else m[0].strip("&|")[0], target], scope, False))
        elif m[0] == "<<<" and reads_input(words):
            Reader(target, self.out, self.ids, self.unknown).commands((*scope, ~next(self.ids)))

    def bodies(self, scope: Scope) -> None:
        """Read past the here-document bodies that start here."""
        docs, self.docs = self.docs, []
        for delimiter, literal, tabs, words in docs:
            lines: list[str] = []
            start = self.i
            while self.i < len(self.text):
                stop = self.text.find("\n", self.i)
                stop = stop if stop >= 0 else len(self.text)
                line = self.text[self.i : stop]
                self.i = stop + 1
                if (line.lstrip("\t") if tabs else line) == delimiter:
                    break
                lines.append(line)
            body = Reader("\n".join(lines), self.out, self.ids, self.unknown)
            if reads_input(words):
                body.commands((*scope, ~next(self.ids)))
                self.data += [(start + a, start + b) for a, b in body.data]  # those inside the script itself
            elif not literal:
                body.quoted(scope, "")
            else:
                self.data.append((start, self.i))
