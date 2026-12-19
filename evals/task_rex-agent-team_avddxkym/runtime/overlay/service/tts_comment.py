"""Expose the stored reviewer text and its visible HTML to native Rex readers."""

import html
import re


def render_comment(markdown):
    """Escape user markup and hide only collapsed disclosures outside code."""
    tokens = re.compile(
        r"(?P<fence>^ {0,3}(?:`{3,}|~{3,}))|(?P<ticks>`+)|<!--.*?-->|</?details(?:\s[^>]*)?>",
        re.I | re.S | re.M,
    )
    text = []
    code = fence = None
    hidden = 0
    offset = 0
    for token in tokens.finditer(markdown):
        if not hidden:
            text.append(markdown[offset : token.start()])
        value = token[0]
        offset = token.end()
        if token["fence"]:
            marker = value.lstrip()
            if fence is None:
                fence = marker
                code = None
            elif (
                marker[0] == fence[0]
                and len(marker) >= len(fence)
                and re.compile(r"[ \t]*\r?(?:\n|$)").match(markdown, offset)
            ):
                fence = None
        elif fence:
            pass
        elif token["ticks"]:
            if code is None:
                code = value
            elif value == code:
                code = None
        elif not code:
            if value.startswith("<!--"):
                continue
            if value.startswith("</"):
                hidden = max(0, hidden - 1)
            elif hidden or not re.search(r"\sopen(?=[\s=>])", value, re.I):
                hidden += 1
            continue
        if not hidden:
            text.append(value)
    if not hidden:
        text.append(markdown[offset:])
    return "<p>" + html.escape("".join(text)).replace("\n", "<br>") + "</p>"


import strawberry
from typing import Optional
from strawberry.types import Info
from .user import Actor


@strawberry.interface
class Comment:
    body: Optional[str]

    @strawberry.field
    def author(self, info: Info) -> Optional[Actor]:
        raise NotImplementedError

    @strawberry.field
    def author_association(self, info: Info) -> str:
        raise NotImplementedError

    @strawberry.field(name="bodyHTML")
    def body_html(self) -> str:
        """Project visible review text for the Rex reader, omitting hidden bot metadata."""
        return render_comment(self.body or "")
