"""roles: which skills a seat reads, from skills/roles.toml."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def table() -> dict[str, Any]:
    return tomllib.loads((SKILLS / "roles.toml").read_text())


def skills(cls: str | None) -> list[str]:
    """The skill folders, under SKILLS, for a ticket of step class `cls`: everyone's, then its
    worker's (a builder's when the class names none)."""
    data = table()
    workers = data["workers"]
    return workers["everyone"] + workers[data["classes"].get(cls, "builder")]


def orchestrator() -> list[str]:
    """The skill folders every orchestrator reads."""
    return table()["workers"]["orchestrator"]


def every() -> list[str]:
    """Every skill folder any worker reads."""
    return list(dict.fromkeys(s for folders in table()["workers"].values() for s in folders))
