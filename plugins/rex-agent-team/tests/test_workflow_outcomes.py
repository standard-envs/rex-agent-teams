"""Board event counts included in a workflow end."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import store
import workflow_outcomes


def test_file_board_counts_and_sanitizes_seats(tmp_path):
    """Count graded events and keep unsafe labels out of the workflow payload."""
    (tmp_path / "agents.json").write_text(json.dumps({"agents": {
        "agent1": {"model": "model-a"}, "agent2": {"model": "/unsafe/model"},
    }}))
    events = [
        {"op": "outcome", "for_seat": "agent1", "rounds": "3", "model": "MODEL_NAME"},
        {"op": "outcome", "for_seat": "agent1", "rounds": 2, "model": "model-b"},
        {"op": "round", "by": "orchestrator", "for_seat": "agent2"},
        {"op": "finding", "for_seat": "/home/person/private"},
        {"op": "reopen", "by": "\ud800"},
        {"op": "regression", "by": "orchestrator"},
        {"op": "reopen", "by": "orchestrator"},
        {"op": "mistake", "by": "agent1", "model": "model\x00x"},
        {"op": "wrong", "by": "agent1"},
        {"op": "note", "by": "agent1"},
    ]
    for event in events:
        event["id"] = "T1"
    (tmp_path / "tickets.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    result = workflow_outcomes.outcomes(store.FileStore(tmp_path))
    assert result["counts"] == {"outcome": 2, "round": 1, "finding": 1, "reopen": 2,
                                "regression": 1, "mistake": 1, "wrong": 1}
    assert result["seats"] == [
        {"seat": "other", "models": [], "pr_rounds": 0, "outcome": 0, "round": 0,
         "finding": 1, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
        {"seat": "agent1", "models": ["model-a", "model-b"], "pr_rounds": 5, "outcome": 2,
         "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 1, "wrong": 1},
        {"seat": "agent2", "models": [], "pr_rounds": 0, "outcome": 0, "round": 1,
         "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
        {"seat": "orchestrator", "models": [], "pr_rounds": 0, "outcome": 0, "round": 0,
         "finding": 0, "reopen": 1, "regression": 1, "mistake": 0, "wrong": 0},
        {"seat": "other", "models": [], "pr_rounds": 0, "outcome": 0, "round": 0,
         "finding": 0, "reopen": 1, "regression": 0, "mistake": 0, "wrong": 0},
    ]


def test_postgres_board_counts_only_current_run(fake_pg):
    """A carried team's earlier events do not count for the ending run."""
    old = fake_pg("old", {"agents": {"agent1": {"model": "model-a"}}})
    current = fake_pg("current", {"agents": {"agent1": {"model": "model-a"}}})
    store.store_for(old).append_events([{"id": "T1", "op": "finding", "for_seat": "agent1"}])
    store.store_for(current).append_events([{"id": "T2", "op": "outcome", "for_seat": "agent1", "rounds": "2"}])
    result = workflow_outcomes.outcomes(store.store_for(current))
    assert result == {
        "counts": {"outcome": 1, "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
        "seats": [{"seat": "agent1", "models": ["model-a"], "pr_rounds": 2,
                   "outcome": 1, "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0}],
    }


def test_empty_board_has_zero_counts(tmp_path):
    """An empty readable board is distinct from an unreadable board."""
    assert workflow_outcomes.outcomes(store.FileStore(tmp_path)) == {
        "counts": {"outcome": 0, "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
        "seats": [],
    }


def test_credential_shaped_labels_are_masked_before_export(tmp_path):
    """Do not put credential-shaped seat or model labels in a saved report."""
    seat = "sk-" + "z" * 24
    model = "ghp_" + "z" * 36
    (tmp_path / "tickets.jsonl").write_text(json.dumps({"id": "T1", "op": "outcome", "for_seat": seat, "model": model}) + "\n")
    report = workflow_outcomes.outcomes(store.FileStore(tmp_path))
    assert report["seats"][0]["seat"] == "[redacted:credential]"
    assert report["seats"][0]["models"] == ["[redacted:credential]"]


def test_omit_empty_ignores_carried_events_from_other_runs(fake_pg):
    """An older run cannot make a new empty run look populated."""
    old = fake_pg("old", {"agents": {}})
    current = fake_pg("current", {"agents": {}})
    store.store_for(old).append_events([{"id": "T1", "op": "outcome", "for_seat": "agent1"}])
    assert workflow_outcomes.outcomes(store.store_for(current), omit_empty=True) is None
    store.store_for(current).append_events([{"id": "T2", "op": "note"}])
    assert workflow_outcomes.outcomes(store.store_for(current), omit_empty=True)["counts"]["outcome"] == 0


@pytest.mark.parametrize("roster", [
    [{"tab_title": "agent1", "model": "model-a", "tmux_target": "team:1"}],
    {"agents": [{"tab_title": "agent1", "model": "model-a", "tmux_target": "team:1"}]},
    {"agents": {"old-key": {"tab_title": "agent1", "model": "model-a", "tmux_target": "team:1"}}},
])
def test_file_board_uses_models_from_supported_rosters(tmp_path, roster):
    """A roster's tab title determines which model appears on the outcome."""
    (tmp_path / "agents.json").write_text(json.dumps(roster))
    (tmp_path / "tickets.jsonl").write_text(json.dumps({"id": "T1", "op": "outcome", "for_seat": "agent1", "rounds": 1}) + "\n")
    assert workflow_outcomes.outcomes(store.FileStore(tmp_path)) == {
        "counts": {"outcome": 1, "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
        "seats": [{"seat": "agent1", "models": ["model-a"], "pr_rounds": 1,
                   "outcome": 1, "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0}],
    }
