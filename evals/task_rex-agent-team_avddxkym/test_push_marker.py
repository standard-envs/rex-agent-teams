"""Regression checks for base pushes waiting indefinitely on the CI marker."""

import runpy
import unittest
from pathlib import Path


class PushMarkerTests(unittest.TestCase):
    def setUp(self):
        self.run_marker = runpy.run_path(
            str(Path(__file__).parent / "task/environment/services/push_marker.py")
        )["run_marker"]
        self.command = 'echo "main moved; tests ran in the local pre-push gate"'
        self.steps = [dict(number=1, status="queued", run=self.command)]

    def test_literal_message_is_executed(self):
        self.assertEqual(
            self.run_marker(self.command, self.steps),
            ("success", "main moved; tests ran in the local pre-push gate\n"),
        )

    def test_new_step_or_changed_command_fails_closed(self):
        for steps in ([], self.steps * 2, [dict(run="echo changed")]):
            self.assertEqual(self.run_marker(self.command, steps)[0], "failure")

    def test_no_workflow_shell_or_substitution(self):
        for command in ('echo "$(id)"', 'echo "ok"; exit 1', "false", 'echo "$HOME"'):
            self.assertEqual(
                self.run_marker(command, [dict(run=command)])[0], "failure"
            )
