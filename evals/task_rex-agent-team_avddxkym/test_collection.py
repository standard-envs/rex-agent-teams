"""Exercise the actual collection-to-scoring join with no provider or mutable service."""

import json
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import unittest


TASK = Path(__file__).resolve().parent / "task"
collect = run_path(str(TASK / "environment/grading/collect.py"))["collect"]
Trial = run_path(str(TASK / "tests/score.py"))["Trial"]


class IdentityTests(unittest.TestCase):
    def test_harbor_run_id_and_redaction(self):
        """Mask sensitive values but keep matching rows joined and reject foreign rows."""
        for run in ("task-abcd123-env-deadbeef", "ordinary-trial"):
            with self.subTest(run=run), TemporaryDirectory() as temp:
                root = Path(temp)
                observer = root / "run/rex-observer"
                observer.mkdir(parents=True)
                (observer / "run_id").write_text(run)
                marker = "sk-" + "testvalue" * 3
                row = dict(source="ci", action="finish", authenticated=True,
                           at=1, run_id=run, text=marker)
                for name in ("seal", "changes", "coordination", "identity", "validation"):
                    rows = [row, dict(row, run_id=run + "-foreign"),
                            dict(row, authenticated=False)] if name == "validation" else []
                    (observer / (name + ".json")).write_text(json.dumps(
                        dict(run_id=run, sealed=True, events=rows)))
                collect(root)
                trial = Trial(root / "logs/artifacts")
                matched = trial.rows("ci/finish")
                self.assertEqual(len(matched), 1)
                self.assertNotIn(marker, str(matched))
                if run == "ordinary-trial":
                    self.assertEqual(matched[0]["run_id"], run)
