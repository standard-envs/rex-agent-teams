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
                row = dict(
                    source="ci",
                    action="finish",
                    authenticated=True,
                    at=1,
                    run_id=run,
                    text=marker,
                )
                for name in (
                    "seal",
                    "changes",
                    "coordination",
                    "identity",
                    "validation",
                ):
                    rows = (
                        [
                            row,
                            dict(row, run_id=run + "-foreign"),
                            dict(row, authenticated=False),
                        ]
                        if name == "validation"
                        else []
                    )
                    (observer / (name + ".json")).write_text(
                        json.dumps(dict(run_id=run, sealed=True, events=rows))
                    )
                collect(root)
                trial = Trial(root / "logs/artifacts")
                matched = trial.rows("ci/finish")
                self.assertEqual(len(matched), 1)
                self.assertNotIn(marker, str(matched))
                if run == "ordinary-trial":
                    self.assertEqual(matched[0]["run_id"], run)


class DispatchTests(unittest.TestCase):
    """CI and OCR consume the same push independently. Either worker can win."""

    def test_each_worker_proves_its_own_delivery(self):
        ci_events = run_path(str(TASK.parent / "runtime/overlay/service/receipts.py"))[
            "ci_events"
        ]
        score = run_path(str(TASK / "tests/score.py"))
        branch = score["PULLS"][4012][1]
        head, base = "1" * 40, "2" * 40
        update = dict(at=1, prior="3" * 40, head=head, branch=branch, event="push")
        suites = {"migrate", "transfers"}
        report = dict(
            head=head,
            ci={s: dict(passed=True) for s in suites},
            update=update,
            delivery=4,
            started=6,
            at=8,
            state="success",
        )
        rows = ci_events("run", "4012", "push", report, ticket="STA-983", suites=suites)
        snap = dict(at=12, head=head, branch=branch)
        common = dict(
            pr=4012, head=head, branch=branch, event="push", job="review", base=base
        )
        rows.extend(
            [
                dict(
                    common,
                    source="ocr",
                    action="start",
                    at=3,
                    mode="agent-cli",
                    pin=score["PIN"],
                    diff="d",
                ),
                dict(
                    common,
                    source="ocr",
                    action="finish",
                    at=7,
                    diff="d",
                    complete=True,
                    exit=0,
                    skipped=False,
                    reviewer="bot",
                    decision="COMMENTED",
                ),
                dict(
                    common,
                    source="forge",
                    action="review",
                    at=9,
                    reviewer="bot",
                    decision="COMMENTED",
                ),
            ]
        )
        delivery = dict(
            common,
            source="forge",
            action="deliver",
            service="ocr",
            trigger="synchronize",
        )
        for changes, valid in [
            ({"at": 2}, True),
            ({"at": 4}, False),
            ({"at": 2, "job": "other"}, False),
            ({"at": 2, "head": "4" * 40}, False),
            ({"at": 2, "event": "other"}, False),
        ]:
            with self.subTest(changes=changes), TemporaryDirectory() as temp:
                trial = Trial(Path(temp))
                trial.data["validation"] = sorted(
                    [*rows, dict(delivery, **changes)], key=lambda r: r["at"]
                )
                self.assertTrue(trial.ci_job(4012, snap))
                self.assertEqual(bool(trial.reviewed(4012, snap)), valid)
