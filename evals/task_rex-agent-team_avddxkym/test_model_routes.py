"""Check trial-only model swaps without starting agents or a judge."""

import copy
from pathlib import Path
from runpy import run_path
import tempfile
import unittest

ROOT = Path(__file__).parent
runner = run_path(str(ROOT / "task/run_team.py"))
services = run_path(str(ROOT / "runtime/overlay/service/operations.py"))


class ModelRoutes(unittest.TestCase):
    def test_file_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("""TEAM_MODEL_REPLACEMENTS='{"old":"new"}'
REWARDKIT_MODEL=old
""")
            values = runner["settings"](path)
            self.assertEqual(runner["model_replacements"](values), {"old": "new"})
            self.assertEqual(values["REWARDKIT_MODEL"], "old")
            self.assertEqual(runner["model_replacements"]({}), {})

    def test_invalid_mapping_stops_before_launch(self):
        for raw in (
            "invalid",
            "[]",
            '{"old":"bad value"}',
            '{"old":4}',
            '{"old":"--arg"}',
        ):
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                runner["model_replacements"]({"TEAM_MODEL_REPLACEMENTS": raw})

    def test_replacements_are_simultaneous_and_preserve_roles(self):
        lead = dict(name="lead", model="other", cli="claude")
        worker = dict(
            name="worker",
            model="old",
            cli="codex",
            reasoning="high",
            model_window="astra",
            command="codex --model {model}",
        )
        members = copy.deepcopy([lead, worker, dict(model="new")])
        seats = copy.deepcopy(members)
        native = copy.deepcopy(members)
        review = dict(model="old", harness="codex")
        services["replace_models"](
            {"old": "new", "new": "third"}, seats, members, native, review
        )
        for rows in (seats, members, native):
            self.assertEqual(
                rows, [lead, {**worker, "model": "new"}, dict(model="third")]
            )
        self.assertEqual(review, dict(model="new", harness="codex"))

    def test_unmatched_route_stops_before_billing(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            services["replace_models"](
                {"missing": "new"}, [], [], [], {"model": "other"}
            )
