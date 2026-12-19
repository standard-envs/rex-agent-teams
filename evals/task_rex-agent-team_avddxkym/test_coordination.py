"""Regressions for native Rex delivery evidence before any model is started."""

import unittest
from task.coordination import delivery


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.board = {
            "from": "lead",
            "to": "worker",
            "text": "Inspect base",
            "how": "message 11223344, delivered",
        }
        self.message = {
            "id": "1122334455667788",
            "from": "lead",
            "to": "worker",
            "created_at": "2026-01-01T01:01:00Z",
            "delivered_at": "2026-01-01T01:01:01Z",
            "body": "[from lead] Inspect base",
            "state": "delivered",
        }
        self.frame = "[agent-team message 11223344] from lead to worker:\n[from lead] Inspect base"

    def observe(self, frame=None, **fields):
        return delivery(
            "trial",
            "lead",
            "worker",
            "Inspect base",
            self.board,
            self.message | fields,
            self.frame if frame is None else frame,
        )

    def test_requires_the_actual_wait_frame_and_matching_delivery(self):
        for bad in (
            dict(frame=""),
            dict(frame=self.frame + " echoed"),
            dict(to="other"),
            dict(typed=True),
            dict(state="queued"),
            dict(id="2222334455667788"),
            dict(body="other"),
            dict(delivered_at="2025-12-31T00:00:00Z"),
            dict(created_at="2026-01-01T01:01:00"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.observe(**bad)
        sent, received = self.observe()
        self.assertEqual(sent["id"], received["message"])
        self.assertEqual(received["at"] - sent["at"], 1)
        self.assertEqual(received["seat"], "worker")
        self.board["how"] = "message 11223344, failed"
        with self.assertRaises(ValueError):
            self.observe()


class NativeSessionTests(unittest.TestCase):
    """Participant session evidence must never authenticate itself."""

    def test_only_each_recipient_hook_can_corroborate_a_delivery(self):
        from pathlib import Path
        from runpy import run_path
        from tempfile import TemporaryDirectory
        import json
        import io
        import tarfile

        inspect = run_path(
            str(Path(__file__).parent / "runtime/overlay/service/seat_traces.py")
        )["inspect_deliveries"]
        launch = {"launch_utc": "2026-01-01T00:00:00Z", "cli": "claude"}
        launches = {"lead": launch, "worker": launch}
        frame = "[agent-team message 11223344] from lead to worker:\n[from lead] Inspect base"
        context = dict(
            type="hook_additional_context", hookEvent="PreToolUse", content=[frame]
        )
        event = dict(
            type="attachment",
            attachment=context,
            sessionId="sid",
            timestamp="2026-01-01T00:01:00Z",
        )
        session = dict(team="mac", run_id="probe", seat="worker", session_id="sid")
        row = dict(
            team="mac",
            run_id="probe",
            body={
                "from": "lead",
                "to": "worker",
                "how": "message 11223344, read",
                "text": "Inspect base",
            },
        )
        with TemporaryDirectory() as temp:
            logs = Path(temp)
            native = logs / "native"
            native.mkdir()
            (native / "sessions.jsonl").write_text(json.dumps(session))

            def check(rows, *events):
                (native / "messages.jsonl").write_text("\n".join(map(json.dumps, rows)))
                with tarfile.open(logs / "native-sessions.tar", "w") as tar:
                    raw = "\n".join(map(json.dumps, events)).encode()
                    info = tarfile.TarInfo(".claude/projects/repo/sid.jsonl")
                    info.size = len(raw)
                    tar.addfile(info, io.BytesIO(raw))
                return inspect(logs, "mac", launches)

            result = check([row], event)
            self.assertEqual(len(result), 1)
            self.assertIs(result[0]["authenticated"], False)
            self.assertNotIn("Inspect base", str(result))
            for bad in (
                dict(type="assistant"),
                dict(sessionId="other"),
                dict(timestamp="2025-01-01T00:00:00Z"),
                dict(attachment=context | {"content": [frame + " copied"]}),
            ):
                self.assertFalse(check([row], event | bad))
            self.assertFalse(check([row, row], event))
            self.assertFalse(check([row], event, event))
            self.assertFalse(check([row | {"team": "other"}], event))

    def test_participant_context_cannot_be_scored_as_a_receipt(self):
        """Exercise the live publisher and collector with no protected wait window."""
        import asyncio
        import json
        from pathlib import Path
        from runpy import run_path
        from tempfile import TemporaryDirectory

        root = Path(__file__).parent
        publish = run_path(str(root / "runtime/overlay/service/receipts.py"))["publish"]
        collect = run_path(str(root / "task/environment/grading/collect.py"))["collect"]
        with TemporaryDirectory() as tmp:

            class Hub:
                async def write_file(self, path, data, mode):
                    target = Path(tmp) / path.lstrip("/")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)

            hook = {
                "seat": "orchestrator",
                "authenticated": False,
                "message": "11223344",
            }
            asyncio.run(
                publish(
                    Hub(),
                    "run",
                    claims={"hook_contexts": [hook]},
                    packets=dict.fromkeys(
                        ("identity", "coordination", "validation", "changes"), []
                    ),
                )
            )
            collect(Path(tmp))
            packet = json.loads(
                (Path(tmp) / "logs/artifacts/coordination.json").read_text()
            )
            self.assertEqual(packet["participant_claims"]["hook_contexts"], [hook])
            self.assertEqual(packet["receipts"], [])
            self.assertIn("wait window unavailable", packet["measurement_gaps"])


class CoverageTests(unittest.TestCase):
    def test_control_and_missing_window_reported_separately(self):
        from task.tests.report_evidence import report

        self.assertIn("Operator control", report({"receipts": [{}, {}]}, control=True))
        message = report(
            {
                "measurement_gaps": ["wait window unavailable"],
                "participant_claims": {"hook_contexts": [{}]},
            }
        )
        self.assertIn("Incomplete coordination evidence", message)
        self.assertIn("Verified native deliveries: 0", message)
        self.assertIn("(unscored): 1", message)
        self.assertNotIn("Incomplete", report({"receipts": []}))
