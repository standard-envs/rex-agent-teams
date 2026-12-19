"""Expose the stored reviewer text and its visible HTML to native Rex readers."""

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
        import html
        import re

        # The emulator stores Markdown. Never inject arbitrary comment markup.
        text = re.sub(r"<!--.*?-->", "", self.body or "", flags=re.S)
        text = re.sub(
            r"<details(?:\s[^>]*)?>.*?</details>", "", text, flags=re.I | re.S
        )
        return "<p>" + html.escape(text).replace("\n", "<br>") + "</p>"
