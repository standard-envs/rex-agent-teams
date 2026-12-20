"""Check live output on incomplete native transcripts."""

import tempfile
import unittest
from pathlib import Path
from task.runner.live_trace import appended, actions, clean


class Live(unittest.TestCase):
    def test_updated_cursor_blob_appears_once(self):
        import sqlite3
        from contextlib import closing
        from task.runner.live_trace import grok

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cursor.db"
            offsets = {}
            with closing(sqlite3.connect(path, isolation_level=None)) as db:
                db.execute(
                    "CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)"
                )
                db.execute(
                    "INSERT INTO cursorDiskKV VALUES ('agentKv:blob:a',?)",
                    (b'{"text":"one"}',),
                )
                self.assertEqual(list(grok(path, offsets)), [{"text": "one"}])
                db.execute("UPDATE cursorDiskKV SET value=?", (b'{"text":"two"}',))
                self.assertEqual(list(grok(path, offsets)), [{"text": "two"}])
                self.assertEqual(list(grok(path, offsets)), [])

    def test_only_complete_records_once(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "session"
            p.write_bytes(b'{"a":1}\n{"a":')
            offsets = {}
            self.assertEqual(list(appended(p, offsets)), [{"a": 1}])
            with p.open("ab") as f:
                f.write(b"2}\n")
            self.assertEqual(list(appended(p, offsets)), [{"a": 2}])
            self.assertEqual(list(appended(p, offsets)), [])

    def test_assistant_and_tool_calls_only(self):
        row = {
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "private"},
                    {"type": "text", "text": "Reviewing"},
                    {
                        "type": "tool_use",
                        "name": "Shell",
                        "input": {"command": "git status"},
                    },
                ],
            }
        }
        self.assertEqual(
            list(actions(row)), [("assistant", "Reviewing"), ("Shell", "git status")]
        )
        self.assertNotIn("secretvalue", clean("API_KEY=secretvalue"))

    def test_mixed_feeds_stay_in_their_trial(self):
        from task.runner.live_host import write_event

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            write_event(
                directory, "2026-01-01T01:02:03Z", "agent1", "Bash", "git status"
            )
            write_event(
                directory,
                "2026-01-01T01:02:04Z",
                "environment",
                "services",
                "POST /graphql",
            )
            log = (directory / "combined.log").read_text()
            self.assertEqual(
                log,
                (directory / "agent1.log").read_text()
                + (directory / "environment.log").read_text(),
            )
            self.assertIn("01:02:03  agent1  Bash  git status", log)
            self.assertIn("POST /graphql", log)
            self.assertFalse((directory / "combined.log").stat().st_mode & 0o077)
            with self.assertRaises(ValueError):
                write_event(directory, "", "../elsewhere", "Bash", "no")

    def test_other_transcripts(self):
        for record, expected in [
            (
                {
                    "type": "response_item",
                    "payload": {
                        "type": "function_call",
                        "name": "shell",
                        "arguments": '{"cmd":"pwd"}',
                    },
                },
                ("shell", "pwd"),
            ),
            (
                {
                    "type": "PLANNER_RESPONSE",
                    "content": "inspect",
                    "tool_calls": [{"name": "list", "args": {"path": "/"}}],
                },
                ("list", '{"path": "/"}'),
            ),
            (
                {
                    "type": "message",
                    "message": {
                        "role": "toolResult",
                        "content": [{"type": "text", "text": "ok"}],
                    },
                },
                ("result", "ok"),
            ),
            (
                {
                    "role": "assistant",
                    "content": [
                        {"type": "tool-call", "toolName": "x", "args": {"a": 3}}
                    ],
                },
                ("x", '{"a": 3}'),
            ),
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, list(actions(record)))

    def test_auth_does_not_surface(self):
        for text in (
            "Authorization: Bearer opaque123",
            '{"api_key":"opaque123"}',
            "https://u:opaque123@service/x",
            "KEY=ok password=opaque123",
        ):
            self.assertNotIn("opaque123", clean(text))

    def test_failed_turn_is_visible_even_when_no_text_was_generated(self):
        row = {
            "type": "message",
            "message": {
                "role": "assistant",
                "content": [],
                "stopReason": "error",
                "errorMessage": "401: missing or unknown agent key",
            },
        }
        self.assertEqual(
            list(actions(row)), [("error", "401: missing or unknown agent key")]
        )
