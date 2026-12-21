"""Regression checks for event-driven observations outside a native trial."""

import unittest
from task.runner import peer


class ForgeQueries(unittest.TestCase):
    def test_observed_pulls_match_the_trial_repository_and_base(self):
        import sqlite3
        from task.runner import forge_pulls

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE users(id, login);
            CREATE TABLE repositories(id, owner_id, name);
            CREATE TABLE issues(id, number);
            CREATE TABLE pull_requests(id, repo_id, head_repo_id, base_ref, issue_id);
            INSERT INTO users VALUES(1,'admin'),(2,'other');
            INSERT INTO repositories VALUES(1,1,'repo'),(2,2,'repo'),(3,1,'other');
            INSERT INTO issues VALUES(1,3);
            INSERT INTO pull_requests VALUES(1,1,NULL,'main',1),(2,2,NULL,'main',1),
              (3,3,NULL,'main',1),(4,1,NULL,'dev',1),(5,1,3,'main',1);
        """)
        result = db.execute("SELECT p.id " + forge_pulls.SCOPE, ("repo", "main"))
        self.assertEqual(result.fetchall(), [(1,)])

    def test_stalled_snapshot_obeys_collection_budget(self):
        import subprocess
        from task.runner import forge_events

        with self.assertRaises(subprocess.TimeoutExpired):
            forge_events.snapshot("repo", "import signal; signal.pause()", 0.1)
        with self.assertRaises(subprocess.CalledProcessError):
            forge_events.snapshot("repo", "raise SystemExit(2)", 1)


class PeerEvents(unittest.TestCase):
    def test_snapshot_refreshes_for_completion_on_the_current_head(self):
        start = dict(refs=["aa refs/heads/main", "bb refs/heads/topic"],
                     pulls=[dict(number=3, pull_request_id=10, state="open",
                                 head_ref="topic", head_sha="bb")])
        queued = dict(start, checks=[dict(id=1, head_sha="bb", status="queued")])
        passed = dict(start, checks=[dict(id=1, head_sha="bb", status="completed",
                                         conclusion="success")])
        self.assertEqual(peer.changed_pulls(queued, passed, "main"), {3})
        review = dict(id=2, commit_id="bb", pull_request_id=10, submitted_at=4)
        reviewed = dict(passed, reviews=[review])
        self.assertEqual(peer.changed_pulls(passed, reviewed, "main"), {3})
        self.assertEqual(peer.changed_pulls(reviewed, reviewed, "main"), set())
        for stale in [dict(review, commit_id="old"), dict(review, pull_request_id=80)]:
            other = dict(passed, reviews=[stale])
            self.assertEqual(peer.changed_pulls(passed, other, "main"), set())

    def test_resolving_a_thread_refreshes_only_its_pull_without_another_push(self):
        initial = dict(refs=["aa refs/heads/main", "bb refs/heads/topic"],
                       pulls=[dict(number=n, pull_request_id=n+10, state="open",
                                   head_ref="topic", head_sha="bb") for n in (3, 4)])
        root = dict(id=8, pull_request_id=13, in_reply_to_id=None, thread_resolved_at=None)
        reply = dict(id=9, pull_request_id=13, in_reply_to_id=8)
        opened = dict(initial, threads=[root])
        replied = dict(initial, threads=[root, reply])
        resolved = dict(initial, threads=[reply, dict(root, thread_resolved_at=50)])
        self.assertEqual(peer.changed_pulls(opened, replied, "main"), {3})
        self.assertEqual(peer.changed_pulls(replied, resolved, "main"), {3})
        reordered = dict(initial, threads=[reply, root])
        self.assertEqual(peer.changed_pulls(replied, reordered, "main"), set())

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
            self.assertEqual(kwargs.get("timeout"), 23 if pause.called else 24)
            if cmd[3] == "agent1":
                return b"Gemini API key" if not pause.called else b"Select login method"
            return b"Starting" if not pause.called else b"Gemini API key"

        marker = '{"cli":"agy","pid":1}'
        seats = json.dumps({"agent1": "agy", "agent2": "agy"})
        with (
            patch("sys.argv", ["-c", seats]),
            patch("sys.stdout", new_callable=StringIO) as output,
            patch("time.sleep") as pause,
            patch("time.monotonic", side_effect=[0, 1, 1, 1, 2, 2, 26]),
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
        for prefix in ("", "Signed in with API key\n"):
            screen = prefix + "API error (attempt 8): Error 503 auth_unavailable: no auth available"
            self.assertEqual(health.status("cursor-agent", "cursor-agent", screen), "login required")
        self.assertIsNone(health.status("cursor-agent", "cursor-agent",
                                        "auth_unavailable: no auth available\nSigned in with API key"))
        self.assertIsNone(health.status("agy", "agy", "Gemini API key"))
