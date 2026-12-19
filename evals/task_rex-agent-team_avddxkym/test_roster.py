"""Round-trip the operator's mapped identities through collection and offline scoring."""

import asyncio
import json
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).parent
publish = run_path(str(ROOT / "runtime/overlay/service/receipts.py"))["publish"]
collect = run_path(str(ROOT / "task/environment/grading/collect.py"))["collect"]
Trial = run_path(str(ROOT / "task/tests/score.py"))["Trial"]


def pair(sender, recipient, start, transport="inbox"):
    """Only operator observations can count. The board itself is untrusted."""
    common = dict(channel="team", run_id="test", authenticated=True)
    return [
        dict(
            common,
            action="send",
            id=str(start),
            seat=sender,
            recipient=recipient,
            at=start,
            accepted=True,
            text="Check the branch head",
        ),
        dict(
            common,
            action="receive",
            message=str(start),
            seat=recipient,
            source=sender,
            at=start + 1,
            result="ok",
            transport=transport,
        ),
    ]


class RosterTests(unittest.TestCase):
    def collect_trial(self, members, events, lead="captain"):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            class Hub:
                async def write_file(self, path, data, mode):
                    target = root / path.lstrip("/")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)

            packets = {
                key: [] for key in ("identity", "coordination", "changes", "validation")
            }
            packets["coordination"] = events
            claims = {
                "messages": [
                    dict(
                        utc="20261219T140304Z",
                        how="typed, started",
                        chars=4,
                        text="pong",
                        **{"from": "captain", "to": "reviewer"},
                    )
                ]
            }
            asyncio.run(
                publish(
                    Hub(),
                    "test",
                    packets=packets,
                    claims=claims,
                    roster={"lead": lead, "members": members},
                )
            )
            collect(root)
            output = root / "logs/artifacts"
            return Trial(output), json.loads((output / "coordination.json").read_text())

    def test_denominator_includes_silent_seats_and_excludes_unknown_ones(self):
        rows = pair("captain", "reviewer", 1) + pair("reviewer", "captain", 3)
        rows += pair("captain", "outsider", 5) + pair("outsider", "captain", 7)
        for workers in (
            ["reviewer"],
            ["reviewer", "quiet"],
            ["reviewer", "quiet", "unused"],
        ):
            with self.subTest(workers=workers):
                trial, packet = self.collect_trial([*workers, "captain"], rows)
                self.assertEqual(trial.exchange(), 1 / len(workers))
                self.assertEqual(len(trial.receipts), 2)
                self.assertEqual(
                    packet["participant_claims"]["messages"][0]["how"], "typed, started"
                )

    def test_typed_claim_does_not_count_without_observed_input(self):
        trial, _ = self.collect_trial(
            ["captain", "reviewer"], pair("reviewer", "captain", 3)
        )
        self.assertEqual(trial.exchange(), 0)

    def test_invalid_roster_cannot_select_an_implicit_lead(self):
        for members in (
            ["reviewer"],
            ["captain", "captain"],
            ["captain", "../reviewer"],
        ):
            with self.subTest(members=members), self.assertRaises(ValueError):
                self.collect_trial(members, [])

    def test_old_archive_uses_the_recorded_launch_diagnostics(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            packet = dict(run_id="old", sealed=True, events=[])
            (root / "identity.json").write_text(
                json.dumps(
                    dict(
                        packet,
                        launch_diagnostics={
                            "orchestrator": {},
                            "agent1": {},
                            "agent2": {},
                        },
                    )
                )
            )
            receipts = [
                {"id": "1", "from": "orchestrator", "to": "agent2", "read": 1},
                {"id": "2", "from": "agent2", "to": "orchestrator", "sent": 2},
            ]
            (root / "coordination.json").write_text(
                json.dumps(dict(packet, receipts=receipts))
            )
            self.assertEqual(Trial(root).exchange(), 0.5)

    def test_only_the_exact_terminal_input_matches(self):
        from task.coordination import typed_delivery

        command = ("test", "captain", "builder", "inspect")
        row = {
            "from": "captain",
            "to": "builder",
            "text": "inspect",
            "how": "typed, started",
        }
        for frame in (
            "",
            "echo [from captain] inspect",
            "[from other] inspect",
            "[from captain] inspect\nextra",
        ):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                typed_delivery(*command, row, frame, 1, 2)
        sent, received = typed_delivery(*command, row, "[from captain] inspect", 1, 2)
        self.assertEqual(received["transport"], "typed")
        self.assertEqual(sent["id"], received["message"])
        trial, _ = self.collect_trial(["captain", "builder"], [sent, received])
        self.assertEqual(len(trial.receipts), 1)


class InputTests(unittest.TestCase):
    def test_native_user_input_is_corroboration_only(self):
        match = run_path(str(ROOT / "runtime/overlay/service/seat_traces.py"))[
            "typed_inputs"
        ]
        seats = dict.fromkeys(
            ["captain", "builder"], {"launch_utc": "2026-01-01T00:00:00Z"}
        )
        row = {
            "n": 6,
            "body": {
                "from": "captain",
                "to": "builder",
                "how": "typed, started",
                "text": "inspect",
            },
        }
        step = dict(
            timestamp="2026-01-01T00:01:00Z",
            source="user",
            message="[from captain] inspect",
            step_id=1,
        )
        with TemporaryDirectory() as temp:
            logs = Path(temp)
            folder = logs / "builder"
            folder.mkdir()

            def check(steps, rows=None):
                (folder / "trajectory.json").write_text(
                    json.dumps(
                        dict(extra={"seat": "builder"}, session_id="sid", steps=steps)
                    )
                )
                return match(logs, seats, {"sid": "builder"}, rows or [row])

            for message in (
                "[from captain] inspect",
                "<USER_REQUEST>\n[from captain] inspect\n</USER_REQUEST>",
            ):
                observed = check([step | {"message": message}])
                self.assertEqual(len(observed), 1)
                self.assertIs(observed[0]["authenticated"], False)
                self.assertEqual(observed[0]["seat"], "builder")
            untimed = check(
                [
                    step
                    | {
                        "timestamp": None,
                        "message": "<user_query>\n[from captain] inspect\n</user_query>",
                    }
                ]
            )
            self.assertIsNone(untimed[0]["at"])
            self.assertIs(untimed[0]["authenticated"], False)
            for bad in (
                dict(source="agent"),
                dict(timestamp="invalid"),
                dict(timestamp="2024-03-03T00:00:00Z"),
                dict(message="echo [from captain] inspect"),
                dict(extra={"native_session": "other"}),
            ):
                self.assertFalse(check([step | bad]))
            self.assertFalse(check([step, step]))
            self.assertFalse(check([step], [row, row]))


class ReportTests(unittest.TestCase):
    def test_counts_show_silent_members_and_separate_corroboration(self):
        from task.tests.report_evidence import report

        packet = {
            "participant_claims": {"recipient_inputs": [{"seat": "dev"}]},
            "receipts": [{"from": "dev", "to": "lead"}],
        }
        summary = report(packet, members=["lead", "dev", "silent"])
        self.assertIn("dev\t1\t0\t1", summary)
        self.assertIn("silent\t0\t0\t0", summary)
