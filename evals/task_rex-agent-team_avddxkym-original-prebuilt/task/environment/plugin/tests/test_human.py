"""human.py: one setting names the person; their seat is that name in lower case, `user` unset."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import human


@pytest.mark.parametrize(
    "raw, seat, name",
    [
        (None, "user", "the user"),
        ("", "user", "the user"),
        ("Sam", "sam", "Sam"),
        ("  Mary   Ann ", "mary-ann", "Mary Ann"),
        ("9lives", "user", "9lives"),
        ("Alexandria Montgomery-Smith-Jones", "alexandria-montgomery-smith-jones", "Alexandria Montgomery-Smith-Jones"),
    ],
)
def test_the_seat_and_the_name_come_from_one_setting(monkeypatch, raw, seat, name):
    if raw is None:
        monkeypatch.delenv("AGENT_TEAM_HUMAN", raising=False)
    else:
        monkeypatch.setenv("AGENT_TEAM_HUMAN", raw)
    assert (human.seat(), human.name()) == (seat, name)


def test_the_title_starts_a_sentence(monkeypatch):
    assert human.title() == "The user"
    monkeypatch.setenv("AGENT_TEAM_HUMAN", "sam")
    assert human.title() == "Sam"
