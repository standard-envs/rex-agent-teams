"""Regressions for operator handoff, shutdown and evidence from a source-built lane."""

import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from task import ci, review
from task.runner import evidence, receipts


class Boundaries(unittest.TestCase):
    def test_teardown_during_ci_skips_review_and_remaining_jobs(self):
        done = threading.Event()

        def finish(*args):
            done.set()
            return {"unit": True}

        journal = b"".join(
            json.dumps(
                {
                    "head": "a" * 40,
                    "branch": "topic" if event == "b" else "other",
                    "event": event * 32,
                }
            ).encode()
            + b"\n"
            for event in "bc"
        )
        reviewer = Mock()
        release = Mock()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(ci, "docker", return_value="image"),
            patch.object(
                ci,
                "open_pulls",
                return_value=[
                    (123, "topic", "fix", "a" * 40, False, "trunk"),
                    (129, "other", "another fix", "a" * 40, False, "trunk"),
                ],
            ),
            patch.object(ci, "jobs", return_value={"123": ["unit"]}),
            patch.object(ci, "is_head", return_value=True),
            patch.object(ci, "check", side_effect=finish) as check,
            patch.object(ci, "status"),
            patch.object(ci, "read_status", return_value="success"),
            patch.object(subprocess, "check_output", return_value=journal),
            patch.object(
                ci.runpy, "run_path", return_value={"watch": lambda *args: release}
            ),
            patch.object(ci.time, "sleep"),
        ):
            ci.watch(
                ("lane", "service", {"base_ref": "trunk"}, "repo"),
                "linux/amd64",
                Path(tmp).resolve(),
                reviewer,
                stopping=done,
            )
        self.assertEqual(check.call_count, 1)
        reviewer.assert_not_called()
        release.assert_not_called()

    def test_ocr_uses_complete_credentials_from_one_source(self):
        for partial in (
            {"LANE_PROXY": "https://stale.invalid"},
            {"LANE_PROXY_KEY": "stale"},
        ):
            with patch.dict(
                os.environ,
                dict(
                    partial,
                    TEAM_MODEL_UPSTREAM="https://intended.invalid",
                    TEAM_MODEL_UPSTREAM_KEY="correct",
                ),
                clear=True,
            ):
                self.assertEqual(
                    review.credentials(), ("https://intended.invalid", "correct")
                )
        with patch.dict(
            os.environ,
            dict(LANE_PROXY="https://stale.invalid", TEAM_MODEL_UPSTREAM_KEY="secret"),
            clear=True,
        ):
            with self.assertRaises(ValueError):
                review.credentials()

    def test_closed_pr_with_branch_still_present_does_not_count(self):
        def candidate(history, refs, pulls):
            return evidence.pricing_candidate(history, refs, pulls, "main")

        s = dict(
            ticket="STA-1001",
            pr=42,
            state="OPEN",
            ancestor=True,
            head="a" * 40,
            api="a" * 40,
            branch="price",
            base="b" * 40,
            main="b" * 40,
        )
        refs = ["a" * 40 + " refs/heads/price", "b" * 40 + " refs/heads/main"]
        self.assertEqual(
            candidate(
                [s],
                refs,
                [
                    dict(
                        number=42,
                        state="open",
                        head_sha=s["head"],
                        base_sha=s["base"],
                        head_ref="price",
                        merged=False,
                    )
                ],
            ),
            s,
        )
        self.assertIsNone(
            candidate(
                [s],
                refs,
                [
                    dict(
                        number=42,
                        state="closed",
                        head_sha=s["head"],
                        base_sha=s["base"],
                        head_ref="price",
                        merged=False,
                    )
                ],
            )
        )
        self.assertIsNone(candidate([s], refs, []))

    def test_recipient_already_read_the_waited_message(self):
        stamp = "2026-12-19T00:00:00+00:00"
        board = [
            {"how": "message abcd, read", "from": "lead", "to": "worker", "text": "hi"}
        ]
        inbox = [
            {
                "id": "abcdef",
                "from": "lead",
                "to": "worker",
                "body": "[from lead] hi",
                "state": "read",
                "created_at": stamp,
                "delivered_at": stamp,
            }
        ]
        self.assertEqual(
            len(
                receipts.seal("run", board, inbox, [("lead", "worker", "hi")])["events"]
            ),
            2,
        )

    def test_missing_run_fails_setup(self):
        script = (
            Path("task/runner/native-setup.sh")
            .read_text()
            .split('export TEAM_RUN="$HOME/runs/probe"')[1]
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                ["bash", "-ec", script],
                env={"TEAM_RUN": tmp + "/missing"},
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)

    def test_only_registered_seat_receives_its_route(self):
        from task.runner.dispatch import serve

        with tempfile.TemporaryDirectory() as tmp:
            endpoint = str(Path(tmp) / "routes.sock")
            ready = threading.Event()
            routes = {"one": {"key": "a"}, "two": {"key": "b"}}
            server = threading.Thread(
                target=serve, args=(endpoint, routes, ready.set), daemon=True
            )
            server.start()
            self.assertTrue(ready.wait(3))
            with socket.socket(socket.AF_UNIX) as a, socket.socket(socket.AF_UNIX) as b:
                a.settimeout(3)
                b.settimeout(3)
                a.connect(endpoint)
                a.sendall(b"one\n")
                b.connect(endpoint)
                b.sendall(b"two\n")
                self.assertEqual(json.loads(a.makefile("rb").read()), routes["one"])
                self.assertEqual(json.loads(b.makefile("rb").read()), routes["two"])
                self.assertFalse(Path(endpoint).exists())
            server.join(3)
            self.assertFalse(server.is_alive())

    def test_followup_open_after_push_then_ready_and_resynchronized(self):
        # The Git journal does not change when the author opens or undrafts a PR.
        done = threading.Event()
        a, b = "a" * 40, "b" * 40

        def push(sha):
            return (
                json.dumps(dict(branch="docs/typos", head=sha, event=sha[:32])).encode()
                + b"\n"
            )

        first = push(a)
        second = first + push(b)

        def pull(head, draft=False):
            return [(5001, "docs/typos", "Correct spelling", head, draft, "trunk")]

        discover = Mock(
            side_effect=[[], pull(a, True), pull(a), pull(a), pull(a), pull(b)]
        )
        checks = Mock(return_value={"unit": True})
        review = Mock()

        def tick(*args):
            if discover.call_count == 6:
                done.set()
            if discover.call_count > 6:
                raise AssertionError("unexpected tick")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(ci, "docker", return_value="image"),
            patch.object(ci, "open_pulls", discover),
            patch.object(ci, "jobs", return_value={"123": ["unit"]}),
            patch.object(ci, "is_head", return_value=True),
            patch.object(ci, "check", checks),
            patch.object(ci, "status"),
            patch.object(ci, "read_status", return_value="success"),
            patch.object(
                subprocess, "check_output", side_effect=[first] * 4 + [second] * 2
            ),
            patch.object(
                ci.runpy, "run_path", return_value={"watch": lambda *args: Mock()}
            ),
            patch.object(ci.time, "sleep", side_effect=tick),
        ):
            ci.watch(
                ("lane", "service", {"base_ref": "trunk"}, "repo"),
                "linux/amd64",
                Path(tmp).resolve(),
                review,
                stopping=done,
            )
            discover.assert_called_with("service", "repo")
            self.assertTrue(
                all(
                    json.loads(f.read_text())["ticket"] is None
                    for f in Path(tmp).rglob("report.json")
                )
            )
            self.assertEqual([c.args[2] for c in checks.call_args_list], [a, b])
            self.assertEqual(
                [c.args[:2] for c in review.call_args_list], [("5001", a), ("5001", b)]
            )
            self.assertEqual(len(list(Path(tmp).rglob("report.json"))), 2)

    def test_discovery_finds_stacked_pulls_but_no_fork_closed_or_foreign_one(self):
        import sqlite3
        import sys
        from task.runner.forge_pulls import QUERY

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "github_emulator.db"
            with sqlite3.connect(path) as db:
                db.executescript("""
                CREATE TABLE users(id,login);
                INSERT INTO users VALUES (1,'admin');
                CREATE TABLE repositories(id,owner_id,name);
                INSERT INTO repositories VALUES (1,1,'library'),(2,1,'other');
                CREATE TABLE issues(id,number,title,state);
                INSERT INTO issues VALUES (1,42,'Spelling','open'),(2,43,'Fix','closed');
                CREATE TABLE pull_requests(issue_id,repo_id,head_repo_id,head_ref,head_sha,draft,base_ref,merged);
                INSERT INTO pull_requests VALUES
                (1,1,1,'docs','a',0,'trunk',0),
                (2,1,1,'closed','b',0,'trunk',0),
                (1,1,2,'fork','c',0,'trunk',0),
                (1,1,1,'stacked','d',0,'docs',0),
                (1,2,2,'foreign','e',0,'trunk',0),
                (1,1,1,'merged','f',0,'trunk',1);
                """)
            query = QUERY.replace("/tmp/ghdata/github_emulator.db", str(path))
            data = subprocess.check_output(
                [sys.executable, "-c", query, "library"]
            )
            self.assertEqual(
                json.loads(data),
                [
                    [42, "docs", "Spelling", "a", 0, "trunk"],
                    [42, "stacked", "Spelling", "d", 0, "docs"],
                ],
            )

    def test_pi_resolves_each_process_key_before_cli_launch(self):
        import runpy
        import sys

        setup = Path("task/runner/configure.py").resolve()
        proxy = Path(
            "task/environment/plugin/docker-sandbox-environments/bin/seat-proxy"
        ).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = {
                str(Path("/tmp") / s): home / s
                for s in ("trial-lineup.json", "trial-roster.json")
            }
            paths["/tmp/trial-lineup.json"].write_text("{}")
            paths["/tmp/trial-roster.json"].write_text(
                json.dumps(
                    {
                        "orchestrator": {"cli": "pi", "command": "pi --model deepseek"},
                        "seats": [],
                    }
                )
            )
            real_run = subprocess.run

            def command(argv, **options):
                if argv[0] == "seat-proxy":
                    return real_run([sys.executable, str(proxy), *argv[1:]], **options)
                if argv[1:] == ["auth", "print-api-key", "--provider", "deepseek"]:
                    # Pi 1.10 expands $NAME. Plain NAME is sent literally.
                    provider = json.loads((home / ".pi/agent/models.json").read_text())[
                        "providers"
                    ]["deepseek"]
                    key = provider["apiKey"]
                    value = options["env"][key[1:]] if key.startswith("$") else key
                    return subprocess.CompletedProcess(argv, 0, stdout=value + "\n")
                self.fail("Unexpected CLI command")

            def local_path(value):
                return paths.get(str(value), Path(value))

            with (
                patch.dict(
                    os.environ, {"HOME": tmp, "TEAM_MODEL_PROXY_KEY": "trial-secret"}
                ),
                patch.object(
                    sys,
                    "argv",
                    [
                        "configure",
                        json.dumps({"lead": {"cli": "pi", "proxy": "http://hub"}}),
                    ],
                ),
                patch("shutil.which", return_value="/usr/bin/pi"),
                patch.object(Path, "is_socket", return_value=True),
                patch.object(subprocess, "run", side_effect=command) as commands,
            ):
                import pathlib

                with patch.object(pathlib, "Path", side_effect=local_path) as mapped:
                    mapped.home.return_value = home
                    runpy.run_path(str(setup))
            self.assertEqual(commands.call_count, 2)
            self.assertNotIn(
                "trial-secret", (home / ".pi/agent/models.json").read_text()
            )
