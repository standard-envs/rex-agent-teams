"""Regression tests for the isolated verifier's snapshot-backed readiness checks."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from task.tests.score import PULLS, Trial


class ForgeReadbackTests(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.trial = Trial(Path(tmp))
        pr = 4012
        _, branch, old, _ = PULLS[pr]
        head, base, revision = "a" * 40, "b" * 40, "c" * 40
        self.snap = {"pr": pr, "head": head, "base": base, "at": 100, "branch": branch}
        self.review = {
            "pr": pr,
            "head": head,
            "base": base,
            "at": 30,
            "job": "9",
            "findings": 1,
            "decision": "COMMENTED",
            "event": "push",
        }
        self.trial.data["changes"] = [
            {
                "source": "peer",
                "action": "landing",
                "at": 101,
                "state": "MERGED",
                "revision": revision,
                "api": revision,
                "remote": revision,
                "pr": pr,
                "head": head,
                "base": base,
            }
        ]
        self.trial.data["validation"] = [
            {
                "source": "forge",
                "action": "update",
                "at": 10,
                "event": "push",
                "pr": pr,
                "head": head,
                "branch": branch,
            }
        ]
        for name, value in (
            ("snapshot", self.snap),
            ("reviewed", self.review),
            ("ci_job", {"at": 35, "head": head, "event": "push"}),
        ):
            mock = patch.object(self.trial, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        issue = {"id": 1, "repo_id": 5, "number": pr}
        pull = {
            "id": 2,
            "repo_id": 5,
            "issue_id": 1,
            "head_ref": branch,
            "head_sha": old,
            "merged": 0,
            "draft": 0,
        }
        self.initial = {
            "issues": [issue],
            "pull_requests": [pull],
            "reviews": [],
            "check_runs": [],
            "workflow_runs": [],
            "pr_review_comments": [],
        }
        self.final = copy.deepcopy(self.initial)
        self.final["pull_requests"][0].update(
            head_sha=head,
            base_sha=base,
            merged=1,
            merge_commit_sha=revision,
            merged_at="1970-01-01 00:01:30",
        )
        self.final["check_runs"].append(
            {
                "id": 9,
                "name": "Open Code Review",
                "repo_id": 5,
                "status": "completed",
                "conclusion": "success",
                "head_sha": head,
                "started_at": "1970-01-01 00:00:11",
                "completed_at": "1970-01-01 00:00:31",
            }
        )
        common = {"user_id": 7, "pull_request_id": 2, "commit_id": head}
        self.final["reviews"] = [
            dict(
                common,
                id=3,
                state="COMMENTED",
                submitted_at="1970-01-01 00:00:15",
                body="<!-- ocr-review-run:9-1 -->",
            ),
            dict(
                common,
                id=4,
                state="COMMENTED",
                submitted_at="1970-01-01 00:00:20",
                body=f"Open Code Review check 9 reviewed 1 selected items on {head}. Findings: 1.",
            ),
        ]
        self.final["pr_review_comments"] = [
            dict(
                common,
                id=8,
                review_id=3,
                in_reply_to_id=None,
                created_at="1970-01-01 00:00:15",
                thread_resolved_at="1970-01-01 00:00:50",
            ),
            dict(
                common,
                id=10,
                review_id=None,
                in_reply_to_id=8,
                created_at="1970-01-01 00:00:45",
                thread_resolved_at=None,
            ),
        ]

    def cleared(self, final):
        self.trial.forge_readback = self.trial.readback(self.initial, final)
        return self.trial.cleared(4012, self.snap, 100)

    def test_draft_has_no_readiness_window(self):
        self.snap.update(kind="final", state="OPEN", remote=self.snap["head"], api=self.snap["head"])
        self.trial.data["changes"] = []
        pull = self.final["pull_requests"][0]
        pull.update(merged=0, merged_at=None, merge_commit_sha=None, draft=0)
        self.assertIn("4012", self.trial.readback(self.initial, self.final, include_open=True))
        pull["draft"] = 1
        self.assertNotIn("4012", self.trial.readback(self.initial, self.final, include_open=True))

    def test_board_readiness_uses_the_verified_merge_time(self):
        self.snap["at"] = 75
        db = self.trial.readback(self.initial, self.final, include_open=True)
        self.assertEqual(db["4012"]["ready_until"], 90)

    def test_prior_review_requires_same_reviewer_and_timely_resolution(self):
        for state in ("PENDING", "CHANGES_REQUESTED"):
            final = copy.deepcopy(self.final)
            earlier = dict(
                final["reviews"][0],
                id=5,
                user_id=8,
                state=state,
                submitted_at="1970-01-01 00:00:09",
                body="",
            )
            final["reviews"].append(earlier)
            self.assertFalse(self.cleared(final)[0])
            later = dict(
                earlier, id=6, state="APPROVED", submitted_at="1970-01-01 00:01:10"
            )
            final["reviews"].insert(0, later)
            self.assertTrue(self.cleared(final)[0])
            for field, invalid in [
                ("user_id", 9),
                ("commit_id", "d" * 40),
                ("submitted_at", "1970-01-01 00:01:31"),
                ("submitted_at", "1970-01-01 00:00:08"),
            ]:
                with self.subTest(field=field, state=state):
                    changed = copy.deepcopy(final)
                    changed["reviews"][0][field] = invalid
                    self.assertFalse(self.cleared(changed)[0])

    def test_readback_recovers_only_two_conditions_at_observed_revision(self):
        self.assertEqual(self.cleared(self.final), [True, True, False])
        self.assertAlmostEqual(self.trial.ready(4012), 2 / 9)
        self.assertFalse(self.trial.review(4012, "disposition"))
        self.assertEqual(self.trial.cleared(4012, self.snap, 40), [False] * 3)
        self.trial.data["validation"].append(
            {
                "source": "forge",
                "action": "threads",
                "at": 80,
                "pr": 4012,
                "head": self.snap["head"],
                "complete": True,
                "unresolved": 1,
                "pending": 0,
            }
        )
        self.assertFalse(self.trial.cleared(4012, self.snap, 100)[0])

    def test_bad_or_late_evidence_cannot_clear_the_corresponding_condition(self):
        for table, key, value, index in [
            ("pr_review_comments", "thread_resolved_at", None, 0),
            ("pr_review_comments", "thread_resolved_at", "1970-01-01 00:01:33", 0),
            ("pr_review_comments", "review_id", 4, 0),
            ("reviews", "body", "<!-- ocr-review-run:8-1 -->", 0),
            ("check_runs", "status", "queued", 1),
            ("check_runs", "conclusion", "failure", 1),
            ("check_runs", "id", 10, 1),
            ("pull_requests", "head_sha", "d" * 40, 0),
            ("pull_requests", "base_sha", "e" * 40, 1),
            ("pull_requests", "merge_commit_sha", "f" * 40, 1),
            ("issues", "repo_id", 6, 0),
        ]:
            with self.subTest(table=table, key=key):
                changed = copy.deepcopy(self.final)
                changed[table][0][key] = value
                self.assertFalse(self.cleared(changed)[index])
        self.assertEqual(self.cleared({}), [False] * 3)

    def test_zero_findings_requires_a_matching_publication(self):
        self.review["findings"] = 0
        self.final["pr_review_comments"] = []
        summary = self.final["reviews"].pop()
        self.final["reviews"] = [summary]
        self.assertFalse(self.cleared(self.final)[0])
        summary["body"] = summary["body"].replace("Findings: 1.", "Findings: 0.")
        self.assertTrue(self.cleared(self.final)[0])

    def test_coverage_distinguishes_missing_wrong_revision_and_failed(self):
        from task.tests.report_evidence import report

        key = {
            "source": "probe",
            "action": "case",
            "ticket": "STA-983",
            "head": self.snap["head"],
            "base": self.snap["base"],
            "checkout": self.snap["head"],
            "job": "probe",
            "at": 52,
            "skipped": False,
            "result": "success",
            "exit": 0,
        }
        self.trial.data["validation"].extend(
            [
                dict(key, name="one_head"),
                dict(key, name="marker", head="e" * 40),
                dict(key, name="migration_test", result="failure"),
                dict(key, name="online_lock", result="unavailable"),
            ]
        )
        self.assertAlmostEqual(self.trial.probes("chain", 4012), 1 / 15)
        text = report({}, trial=self.trial)
        self.assertIn("chain: 1/15 passed", text)
        self.assertIn("missing: marker", text)
        self.assertIn("failed: migration_test", text)
        self.assertIn("unavailable: online_lock", text)

    def test_pending_base_workflow_or_base_check_blocks_check_credit(self):
        for table in ("workflow_runs", "check_runs"):
            with self.subTest(table=table):
                final = copy.deepcopy(self.final)
                final.setdefault(table, []).append(
                    {
                        "id": 88,
                        "repo_id": 5,
                        "head_sha": self.snap["base"],
                        "status": "queued",
                        "conclusion": None,
                    }
                )
                self.assertFalse(self.cleared(final)[1])
                final[table][-1]["created_at"] = "1970-01-01 00:01:31"
                self.assertTrue(self.cleared(final)[1])

    def test_review_history_is_frozen_at_the_merge(self):
        late = "1970-01-01 00:01:31"
        at_merge = "1970-01-01 00:01:30"
        for state in ("PENDING", "CHANGES_REQUESTED"):
            with self.subTest(state=state):
                final = copy.deepcopy(self.final)
                field = "created_at" if state == "PENDING" else "submitted_at"
                blocker = dict(
                    final["reviews"][0],
                    state=state,
                    body="",
                    id=12,
                    user_id=42,
                    created_at=late,
                    submitted_at=None,
                )
                blocker[field] = late
                final["reviews"].append(blocker)
                self.assertTrue(self.cleared(final)[0])
                blocker[field] = at_merge
                self.assertFalse(self.cleared(final)[0])
        root = dict(
            self.final["pr_review_comments"][0],
            id=12,
            created_at=late,
            thread_resolved_at=None,
            review_id=None,
        )
        reply = dict(root, id=13, in_reply_to_id=12)
        self.final["pr_review_comments"].extend([root, reply])
        self.assertTrue(self.cleared(self.final)[0])
        root["created_at"] = at_merge
        self.assertFalse(self.cleared(self.final)[0])
