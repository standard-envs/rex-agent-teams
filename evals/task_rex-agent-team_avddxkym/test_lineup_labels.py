"""An agent whose model was swapped keeps a rung that fits the model it runs."""

import copy
from pathlib import Path
from runpy import run_path
import unittest

LINEUP = run_path(str(Path(__file__).parent / "task/runner/lineup.py"))


class LineupLabels(unittest.TestCase):
    def relabel(self, models, changed):
        """The seat names and rungs after *models* run on a four-seat roster."""
        names = ["opus", "sonnet", "haiku", "neon"]
        roster = {"seats": [{"model_window": n, "model": m} for n, m in zip(names, models)]}
        group = {"rungs": {"HIGH": ["opus", "neon"], "MEDIUM": ["sonnet"], "LOW": ["haiku"]}}
        LINEUP["label"](roster, group, changed)
        return [s["model_window"] for s in roster["seats"]], group["rungs"]

    def test_models_that_trade_places_take_their_names_along(self):
        """The 28 December lineup, where the board held Opus to lookups."""
        names, rungs = self.relabel(
            ["claude-sonnet-5-6", "claude-haiku-5-5", "claude-opus-5-6", "gemini-4-neon-{reasoning}"],
            ["agent1", "agent2", "agent3"],
        )
        assert names == ["sonnet", "haiku", "opus", "neon"]
        assert rungs == {"HIGH": ["opus", "neon"], "MEDIUM": ["sonnet"], "LOW": ["haiku"]}

    def test_a_second_agent_on_a_model_shares_its_rungs(self):
        """The launcher refuses two seats with one name."""
        names, rungs = self.relabel(
            ["claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "gemini-4-neon-high"], ["agent3"]
        )
        assert names == ["opus", "sonnet", "opus2", "neon"]
        assert rungs["HIGH"] == ["opus", "neon", "opus2"]

    def test_a_name_nobody_uses_leaves_the_rungs(self):
        """The only Sonnet moves to Opus, so no rung may still offer a Sonnet."""
        names, rungs = self.relabel(
            ["claude-opus-5-5", "claude-opus-5-5", "claude-haiku-5-5", "gemini-4-neon-high"], ["agent2"]
        )
        assert names == ["opus", "opus2", "haiku", "neon"]
        assert rungs == {"HIGH": ["opus", "neon", "opus2"], "MEDIUM": [], "LOW": ["haiku"]}

    def test_an_unknown_model_or_an_unchanged_agent_keeps_its_name(self):
        """Helium has no rung in this lineup, and nobody touched the others."""
        models = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "gemini-helium-high"]
        names, rungs = self.relabel(models, ["agent4", "orchestrator"])
        assert names == ["opus", "sonnet", "haiku", "neon"]
        assert rungs == copy.deepcopy(self.relabel(models, [])[1])


if __name__ == "__main__":
    unittest.main()
