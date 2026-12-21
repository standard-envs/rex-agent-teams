"""Every lineup's `rungs`: each seat on one rung, or on XHIGH and HIGH both, where its launch effort
picks, so the lanes a team starts are fixed; and the names are the roster's `model_window`s, so a
rung never names a seat the lineup lacks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGINS / "rex-agent-team" / "scripts"))
import orchestra

LINEUPS = sorted(
    p
    for p in [*(PLUGINS / "rex-agent-team" / "lineups").glob("*.json"), *(PLUGINS / "rex-issue-lanes" / "lineups").glob("*.json")]
    if not p.stem.endswith("roster")
)
RUNGS = ["XHIGH", "HIGH", "MEDIUM", "LOW"]


@pytest.mark.parametrize("path", LINEUPS, ids=lambda p: p.stem)
def test_every_seat_sits_on_one_rung_or_on_both_top_rungs(path):
    _, seats = orchestra.load_lineup(path)
    rungs = json.loads(path.read_text())["rungs"]
    assert list(rungs) == RUNGS
    for name in {n for names in rungs.values() for n in names}:
        on = [r for r in RUNGS if name in rungs[r]]
        assert len(on) == 1 or on == ["XHIGH", "HIGH"], f"{name} on {on} in {path.name}"
    named = {n for names in rungs.values() for n in names}
    windows = {s["model_window"] for s in seats if s["role"] != "orchestrator"}
    assert named == windows


@pytest.mark.parametrize("path", LINEUPS, ids=lambda p: p.stem)
def test_every_model_listed_on_both_top_rungs_launches_on_xhigh(path):
    # Listed on both and launched below xhigh, a seat sits on HIGH, so a lineup that means it for XHIGH
    # would lose it there without a word.
    _, seats = orchestra.load_lineup(path)
    rungs = json.loads(path.read_text())["rungs"]
    top = set(rungs["XHIGH"]) & set(rungs["HIGH"])
    efforts = {s["model_window"]: s["reasoning"] for s in seats if s["role"] != "orchestrator"}
    assert {w: efforts[w] for w in top if efforts[w] not in orchestra.board.TOP_EFFORTS} == {}


@pytest.mark.parametrize("path", [p for p in LINEUPS if "neon" in p.read_text()], ids=lambda p: p.stem)
def test_two_model_families_can_take_a_review(path, tmp_path):
    # A review is XHIGH work and goes to another family than the builder's. 2026-12-09: with Opus
    # alone on XHIGH, a ticket waited 193 minutes for it.
    _, seats = orchestra.load_lineup(path)
    agents = {s["tab"]: s for s in seats}
    (tmp_path / "lineup.json").write_text(json.dumps({**json.loads(path.read_text()), "agents": agents}))
    top = {s["cli"] for tab, s in agents.items() if orchestra.board.seat_rung(tmp_path, tab) == "XHIGH" and s["role"] != "orchestrator"}
    assert top == {"claude", "agy"}


def test_a_cloud_lanes_rungs_are_the_mac_teams():
    lane = PLUGINS / "rex-agent-team" / "docker-sandbox-environments" / "lane.json"
    mac = PLUGINS / "rex-agent-team" / "lineups" / "mac.json"
    assert json.loads(lane.read_text())["rungs"] == json.loads(mac.read_text())["rungs"]
