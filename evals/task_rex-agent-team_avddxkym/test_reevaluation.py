"""Regression checks for event-driven observations outside a native trial."""

import unittest
from task.runner import peer


class PeerEvents(unittest.TestCase):
    def test_ignore_opening_idle_duplicate_and_unrelated_changes(self):
        initial = {
            "refs": ["aa refs/heads/main", "bb refs/heads/topic"],
            "pulls": [
                dict(
                    number=3,
                    state="open",
                    head_ref="topic",
                    head_sha="bb",
                    base_sha="aa",
                )
            ],
        }
        updated = {
            "refs": ["aa refs/heads/main", "cc refs/heads/topic"],
            "pulls": [dict(initial["pulls"][0], head_sha="cc")],
        }
        self.assertEqual(peer.changed_pulls(initial, initial, "main"), set())
        self.assertEqual(peer.changed_pulls(initial, updated, "main"), {3})
        self.assertEqual(
            peer.changed_pulls(updated, dict(updated, checks=[{}]), "main"), set()
        )
        self.assertEqual(
            peer.changed_pulls(
                updated, dict(updated, refs=["ff refs/heads/main"]), "main"
            ),
            {3},
        )
        self.assertEqual(
            peer.changed_pulls(initial, dict(initial, pulls=[]), "main"), set()
        )
        self.assertEqual(
            peer.changed_pulls(dict(initial, pulls=[]), initial, "main"), {3}
        )


class Readiness(unittest.TestCase):
    def test_first_seat_loses_login_while_second_starts(self):
        """Replay the lane check across two startup samples."""
        from pathlib import Path
        import json
        import runpy
        from io import StringIO
        from unittest.mock import patch

        def screen(cmd, **kwargs):
            if cmd[3] == "agent1":
                return b"Gemini API key" if not pause.called else b"Select login method"
            return b"Starting" if not pause.called else b"Gemini API key"

        marker = '{"cli":"agy","pid":1}'
        seats = json.dumps({"agent1": "agy", "agent2": "agy"})
        with (
            patch("sys.argv", ["-c", seats]),
            patch("sys.stdout", new_callable=StringIO) as output,
            patch("time.sleep") as pause,
            patch("time.monotonic", side_effect=[0, 1, 26]),
            patch.object(Path, "read_text", side_effect=[marker, "agy", "1 (agy) S"] * 4),
            patch("subprocess.check_output", side_effect=screen),
        ):
            runpy.run_path(str(Path(__file__).parent / "task/runner/client_health.py"), run_name="__main__")
        assert json.loads(output.getvalue()) == {"agent1": "login required"}

    def test_failed_capture_is_not_a_login_diagnosis(self):
        from unittest.mock import patch
        import subprocess
        from task.runner import client_health as health

        with (
            patch.object(
                health.Path,
                "read_text",
                side_effect=[
                    '{"cli":"agy","pid":1}',
                    "agy",
                    "1 (agy) S",
                ],
            ),
            patch.object(
                health.subprocess,
                "check_output",
                side_effect=subprocess.CalledProcessError(4, "rex"),
            ),
        ):
            self.assertEqual(health.diagnose("worker", "agy"), "terminal unavailable")

    def test_native_screen_distinguishes_auth_from_pending(self):
        from task.runner import client_health as health

        self.assertEqual(
            health.status("agy", "agy", "Select login method"), "login required"
        )
        self.assertEqual(health.status("agy", "agy", "Starting"), "waiting for client")
        self.assertIsNone(health.status("agy", "agy", "Gemini API key"))
