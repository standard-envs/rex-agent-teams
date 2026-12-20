"""secrets_hidden: a tool's result with its secrets hidden.

A secret is a token in one of the forms its issuer gives it, a private key, the password in a
connection string, the value in SOME_TOKEN=value, or the value of one of this machine's own secret
environment variables, wherever it is printed. Any other password looks like any other word, and is
not found.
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
    # a private key, or the start of one that was cut off, with any Proc-Type and DEK-Info lines
    r"|-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"
    r"(?:.*?-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|(?:\\n|[A-Za-z0-9+/=\s,:-]){60,})"
    r"|(?i:(?<=secret_access_key)|(?<=secretaccesskey))(?P<is>[\"']?\s*[=:]\s*[\"']?)[A-Za-z0-9/+=]{40}"
    # SOME_TOKEN=value, as `env` and `ps` print it; a real one has a digit, and a place for one does not
    r"|(?:(?<=KEY)|(?<=TOKEN)|(?<=SECRET)|(?<=PASSWORD)|(?<=PASSWD))(?P<eq>=[\"']?)(?=[^\s\"']*\d)[A-Za-z0-9+/=_.~-]{16,}",
    re.DOTALL,
)
PASSWORD = re.compile(  # scheme://user:password@host
    r"(\b[a-z][a-z0-9+.-]*://([^\s:/@]*):)"
    r"(?!(?:\2|password|passwd|pass|pw|secret|\*+"  # an example, or a place for one, and nothing more
    r"|\$?\{[^\s@{}]*\}|<[^\s@<>]*>|(?-i:\$[A-Z_][A-Z0-9_]*)|%s|%\(\w+\)s)@)"
    r"[^\s@/]+(@)(?!sha256:)",  # docker://image:tag@sha256:... is no login
    re.IGNORECASE,
)
# A cookie header's value: inside its quotes, or its `name=value; ...` pairs. What follows stays, so a
# one-line JSON log or a message that only names the header keeps the rest of its line.
COOKIE = re.compile(
    r"""(?i)(?<![\w-])((?:set-)?cookie(?:\\*["'])?[ \t]*:[ \t]*)"""
    r"""(?:(?<=["'])|(\\*["']))?"""
    r"""(?:(?<=["'])[^"'\\\r\n]+|[^\s;="'\\]+=[^\s;"'\\]*(?:;[ \t]*[^\s;="'\\]+(?:=[^\s;"'\\]*)?)*)"""
)
NAMED = re.compile(r"(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)$", re.IGNORECASE)


def own() -> list[str]:
    """The values of this machine's secret environment variables, longest first. A short one could be
    part of an ordinary word."""
    found = {v for k, v in os.environ.items() if NAMED.search(k) and len(v) >= 16}
    return sorted(found, key=len, reverse=True)


def hide(value: Any) -> Any:
    """`value`, of any JSON shape, with the secrets in its text hidden."""
    if isinstance(value, str):
        for secret in own():
            value = value.replace(secret, HIDDEN)
        value = PASSWORD.sub(rf"\1{HIDDEN}\3", TOKENS.sub(lambda m: (m["is"] or m["eq"] or "") + HIDDEN, value))
        return COOKIE.sub(lambda m: m[1] + (m[2] or "") + HIDDEN, value)
    if isinstance(value, list):
        return [hide(v) for v in value]
    if isinstance(value, dict):
        return {
            hide(k): HIDDEN if isinstance(k, str) and k.lower() in ("cookie", "set-cookie") else hide(v)
            for k, v in value.items()
        }
    return value
