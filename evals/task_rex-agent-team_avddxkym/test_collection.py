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

    def test_missing_ci_records_are_distinct_from_a_failed_suite(self):
        from task.runner.receipts import ci_events
        from types import SimpleNamespace
        audit = run_path(str(TASK / "tests/audit.py"))
        branch = audit["PULLS"][4012][1]
        head = "1" * 40
        suites = {"migrate", "transfers"}
        report = dict(head=head, ci={s: dict(passed=s=="migrate") for s in suites},
                      delivery=4, started=6, at=8, state="failure",
                      update=dict(at=1, prior="3"*40, head=head, branch=branch, event="push"))
        rows = ci_events("run", "4012", "push", report, ticket="STA-983", suites=suites)
        with TemporaryDirectory() as temp:
            trial = Trial(Path(temp))
            trial.snapshot = lambda pr: dict(at=12, head=head, branch=branch)
            def grade(events):
                trial.data["validation"] = sorted(events, key=lambda r: r["at"])
                return audit["measure"](SimpleNamespace(trial=trial), "ci:4012")["status"]
            self.assertEqual(grade(rows), "fail")
            for index, row in enumerate(rows):
                with self.subTest(row=row["action"]):
                    self.assertEqual(grade(rows[:index]+rows[index+1:]), "incomplete")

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


class ArchiveTests(unittest.TestCase):
    """Verify the collector-to-grader transfer without running or trusting a solver."""

    def test_failed_startup_cannot_produce_a_grading_archive(self):
        package = run_path(str(TASK / "environment/grading/collect.py"))["package"]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            packets = root / "packets"
            packets.mkdir()
            collect(root, packets)
            archive = root / "rex_final.tar.gz"
            with self.assertRaisesRegex(ValueError, "observer.*identity"):
                package(packets, root / "run/rex-observer/replay", archive)
            self.assertFalse(archive.exists())

    def test_archive_carries_evidence_and_no_previous_job_results(self):
        package = run_path(str(TASK / "environment/grading/collect.py"))["package"]
        restore = run_path(str(TASK / "tests/restore.py"))["restore"]
        stage = run_path(str(TASK.parent / "runtime/overlay/service/operations.py"))[
            "stage_evidence"
        ]
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            packets = root / "packets"
            packets.mkdir()
            for key in ("identity", "changes", "coordination", "validation"):
                (packets / (key + ".json")).write_text(
                    json.dumps(dict(run_id="trial", sealed=True, events=[]))
                )
            # A packet cannot vouch for its own readback, even in a sealed archive.
            incoming = packets / "validation.json"
            forged = dict(json.loads(incoming.read_bytes()), forge_readback={"4012": {"checks": True}})
            incoming.write_text(json.dumps(forged))
            logs = root / "agent"
            (logs / "seat").mkdir(parents=True)
            (logs / "seat/trajectory.json").write_text("ATIF sample")
            (logs / "native-sessions.tar").write_text("private")
            (logs / "operator-projection.json").write_text(
                '{"identity":[{"run_id":"trial"}]}'
            )
            (root / "native").mkdir()
            (root / "native/commits").mkdir()
            (root / "native/commits/head.bundle").write_bytes(b"candidate")
            (root / "native/.env").write_text("private")
            (root / "native/reward.json").write_text("old result")
            files = root / "files"
            stage(logs, root / "native", files)
            archive = root / "trial.tar.gz"
            package(packets, files, archive)
            support = root / "evidence"
            restore(archive, root / "out", support)
            self.assertNotIn("forge_readback", json.loads((root / "out/validation.json").read_bytes()))
            self.assertEqual((support / "packets/validation.json").read_bytes(), incoming.read_bytes())
            self.assertEqual(
                (support / "agent/seat/trajectory.json").read_text(), "ATIF sample"
            )
            self.assertEqual(
                (support / "native/commits/head.bundle").read_bytes(), b"candidate"
            )
            self.assertEqual(len(list((root / "out").iterdir())), 4)
            for name in (
                "agent/native-sessions.tar",
                "native/.env",
                "native/reward.json",
            ):
                self.assertFalse((support / name).exists())
            (files / "agent/operator-projection.json").write_text(
                '{"identity":[{"run_id":"other"}]}'
            )
            with self.assertRaisesRegex(ValueError, "different trial"):
                package(packets, files, root / "mixed.tar.gz")

    def test_reject_unsafe_member(self):
        import tarfile

        restore = run_path(str(TASK / "tests/restore.py"))["restore"]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("../escape", "/absolute", "agent/link"):
                with self.subTest(member=name):
                    with tarfile.open(root / "bad.tar.gz", "w:gz") as tar:
                        entry = tarfile.TarInfo(name)
                        if name.endswith("link"):
                            entry.type = tarfile.SYMTYPE
                            entry.linkname = "/"
                        tar.addfile(entry)
                    with self.assertRaisesRegex(ValueError, "Invalid evidence member"):
                        restore(root / "bad.tar.gz", root / "out", root / "replay")
