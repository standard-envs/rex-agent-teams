"""secrets_hidden: a tool's result with its secrets hidden.

A secret is a token in one of the forms its issuer gives it, a private key, the password in a
connection string, the value in SOME_TOKEN=value or a URL query token=/access_token=, or the value
of one of this machine's own secret environment variables, wherever it is printed. Any other
password looks like any other word, and is not found.
"""

from __future__ import annotations

import os
import re
from typing import Any

HIDDEN = "[secret hidden]"
TOKENS = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"  # never from inside a word: task-runner is no sk- key
    r"sk-(?:ant-|proj-|or-)?[A-Za-z0-9_-]{20,}"  # Anthropic, OpenAI, OpenRouter
    r"|(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{30,}"  # GitHub
    r"|(?:AKIA|ASIA)[A-Z0-9]{16}"  # AWS
    r"|AIza[A-Za-z0-9_-]{35}|ya29\.[A-Za-z0-9_-]{20,}"  # Google
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"  # Slack
    r"|(?:sk|rk)_live_[A-Za-z0-9]{16,}"  # Stripe
    r"|lin_api_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{30,}"  # Linear, Hugging Face, npm
    r"|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"  # JWT
    r"|(?<=/gateways/sk/)[A-Za-z0-9_-]{16,}"  # a Docker MCP gateway URL's key, as `pi mcp list` prints it (2026-12-19)
    r"|(?<=//lane-keys:7070/)[0-9a-fA-F]{48}(?![A-Za-z0-9_-])"  # a plain-Docker rex-keys MCP URL's 48-hex stand-in token
    # a private key, or the start of one that was cut off, with any Proc-Type and DEK-Info lines
    r"|-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"
    r"(?:.*?-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|(?:\\n|[A-Za-z0-9+/=\s,:-]){60,})"
    r"|(?i:(?<=secret_access_key)|(?<=secretaccesskey))(?P<is>[\"']?\s*[=:]\s*[\"']?)[A-Za-z0-9/+=]{40}"
    # SOME_TOKEN=value, as `env` and `ps` print it; a real one has a digit, and a place for one does not
    r"|(?:(?<=KEY)|(?<=TOKEN)|(?<=SECRET)|(?<=PASSWORD)|(?<=PASSWD))(?P<eq>=[\"']?)(?=[^\s\"']*\d)[A-Za-z0-9+/=_.~-]{16,}"
    # URL query ?token=... / &access_token=... (such as GitHub raw download_url); includes %XX escapes, stops before &, #, quotes or \
    r"|(?i:(?<=[?&]token=)|(?<=[?&]access_token=))(?=(?:%[0-9A-Fa-f]{2}|[A-Za-z0-9+/=_.~-])*(?:\d|%[0-9A-Fa-f]{2}))(?:%[0-9A-Fa-f]{2}|[A-Za-z0-9+/=_.~-]){16,}",
    re.DOTALL,
)
PASSWORD = re.compile(  # scheme://user:password@host
    r"(\b[a-z][a-z0-9+.-]*://([^\s:/@]*):)"
    r"(?!(?:\2|password|passwd|pass|pw|secret|\*+"  # an example, or a place for one, and nothing more
    r"|\$?\{[^\s@{}]*\}|<[^\s@<>]*>|(?-i:\$[A-Z_][A-Z0-9_]*)|%s|%\(\w+\)s)@)"
    r"[^\s@/]+(@)(?!sha256:)",  # docker://image:tag@sha256:... is no login
    re.IGNORECASE,
)
# A cookie header, with the quote (escaped or not) of the string it sits in, if any.
COOKIE = re.compile(r"""(?i)(?<![\w-])(\\*["'])?(?:set-)?cookie(?:\\*["'])?[ \t]*:[ \t]*""")
QUOTE = re.compile(r"""\\*["']""")
# A cookie value: `name=...` (the name may be empty), or one bare token alone before `;` or the line's end.
# Prose that only names the header ("Set-Cookie: flag on login") is neither.
# An array's `]` and then what may follow a JSON value.
ARRAY_END = re.compile(r"""\][ \t]*(?:[,}\]\r\n]|\\*["']|\Z)""")
LINE_END = re.compile(r"[\r\n]")
PAIR = re.compile(r"""[^\s;="'\\]*=|[^\s;"'\\]+(?=[;\r\n]|\Z)""")
NAMED = re.compile(r"(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)$", re.IGNORECASE)


# What every match of the patterns above contains, for `may_hold`: a new pattern needs its fixed part here.
FIXED = (
    "sk-", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "AKIA", "ASIA", "AIza", "ya29.", "xoxa-", "xoxb-",
    "xoxp-", "xoxr-", "xoxs-", "sk_live_", "rk_live_", "lin_api_", "hf_", "npm_", "eyJ", "/gateways/sk/", "//lane-keys:7070/", "PRIVATE KEY",
    "KEY=", "TOKEN=", "SECRET=", "PASSWORD=", "PASSWD=", "\\u", "\\/",  # the last two: JSON can spell any of these with them
)  # fmt: skip
FIXED_ANY_CASE = ("cookie", "secret_access_key", "secretaccesskey", "?token=", "&token=", "?access_token=", "&access_token=")


def own() -> list[str]:
    """The values of this machine's secret environment variables, longest first. A short one could be
    part of an ordinary word."""
    found = {v for k, v in os.environ.items() if NAMED.search(k) and len(v) >= 16}
    return sorted(found, key=len, reverse=True)


def closing(text: str, i: int, q: str) -> int:
    """Where the string opened by `q` (a quote after k backslashes; k > 0 inside an encoded string) ends,
    scanning from `i`: at its closing quote, else at the line's end. A quote after a run of n backslashes
    closes it when n - k is a multiple of 2 ** (k + 1), so an escaped quote never does."""
    k = len(q) - 1
    for m in re.compile(r"[\r\n]|" + re.escape(q[-1])).finditer(text, i):
        if m[0] != q[-1]:
            return m.start()
        n = m.start()
        while n > i and text[n - 1] == "\\":
            n -= 1
        if (run := m.start() - n) >= k and (run - k) % 2 ** (k + 1) == 0:
            return m.start() - k
    return len(text)


def hidden_already(text: str, start: int, around: str | None) -> bool:
    """Whether the value at `start` is the hidden mark alone, as `cookies_hidden` wrote it: text read
    back stays as it was, and a value that only starts with the mark is still hidden."""
    if text.startswith("[" + HIDDEN, start):
        return bool(ARRAY_END.match(text, start + 1 + len(HIDDEN)))
    q = QUOTE.match(text, start)
    if q and not around:  # a raw header's quoted value is hidden to the line's end, quote and all
        return False
    i = q.end() if q else start
    if not text.startswith(HIDDEN, i):
        return False
    i += len(HIDDEN)
    close = q[0] if q else around
    return text.startswith(close, i) if close else i == len(text) or bool(LINE_END.match(text, i))


def cookies_hidden(text: str) -> str:
    """`text` with each cookie header's value hidden. A value ends at the closing quote of its own
    string, at the `]` of its JSON array, or at the closing quote of the string the header sits in (a
    JSON field, a quoted -H argument), else at the end of its line, so what follows it stays."""
    out, at, no_bracket = [], 0, len(text)  # no `]` from no_bracket on
    for m in COOKIE.finditer(text):
        start = m.end()
        if m.start() < at:
            continue
        if hidden_already(text, start, m[1]):
            continue
        if text.startswith("[", start):  # Set-Cookie as an array: its elements, string by string, over lines
            start = end = start + 1
            while end < no_bracket and text[end] != "]":
                if q := QUOTE.match(text, end):
                    end = closing(text, q.end(), q[0])
                    end += len(q[0]) if text.startswith(q[0], end) else 1
                else:
                    end += 1
            if end >= no_bracket:
                no_bracket = min(no_bracket, start)
            if end >= no_bracket or not ARRAY_END.match(text, end):  # `[sid]=...` in a raw header: to its line's end
                stop = LINE_END.search(text, start)
                start, end = start - 1, stop.start() if stop else len(text)
        elif (q := QUOTE.match(text, start)) and m[1]:  # a field of JSON or a quoted string: its own string
            start = q.end()
            end = closing(text, start, q[0])
        elif q:  # a raw header whose value is quoted: what follows the quote is the header too
            stop = LINE_END.search(text, start)
            end = stop.start() if stop else len(text)
        elif m[1]:
            end = closing(text, start, m[1])
        elif PAIR.match(text, start):
            stop = LINE_END.search(text, start)
            end = stop.start() if stop else len(text)
        else:
            continue
        out += [text[at:start], HIDDEN]
        at = end
    return "".join(out) + text[at:]


def may_hold(text: str, mine: list[str]) -> bool:
    """Whether `hide` could change anything in `text`, a JSON line or plain text: a quick look for the parts
    a secret cannot do without. `mine` is this machine's own secret values, as `text` would spell them."""
    if any(part in text for part in (*FIXED, *mine)) or ("://" in text and "@" in text):
        return True
    low = text.casefold()
    return any(part in low for part in FIXED_ANY_CASE)


def hide(value: Any, mine: list[str] | None = None) -> Any:
    """`value`, of any JSON shape, with the secrets in its text hidden. The environment is read once
    per call (`mine`), not once per string: a run's events hold thousands of strings."""
    if mine is None:
        mine = own()
    if isinstance(value, str):
        for secret in mine:
            value = value.replace(secret, HIDDEN)
        value = PASSWORD.sub(rf"\1{HIDDEN}\3", TOKENS.sub(lambda m: (m["is"] or m["eq"] or "") + HIDDEN, value))
        return cookies_hidden(value)
    if isinstance(value, list):
        return [hide(v, mine) for v in value]
    if isinstance(value, dict):
        return {
            hide(k, mine): HIDDEN if isinstance(k, str) and k.lower() in ("cookie", "set-cookie") else hide(v, mine)
            for k, v in value.items()
        }
    return value
