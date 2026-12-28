"""Exercise the live Git observation and the native, trace-backed ownership join."""

import asyncio
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock

from task.runner import receipts
from task.tests.score import PULLS, Trial


class ObservedOwnership(unittest.TestCase):
    def test_snapshot_after_pipeline_and_probe_drain_even_if_review_fails(self):
        import runpy
        import sys
        from unittest.mock import patch
        runner = Path(__file__).resolve().parent / "task/runner"
        with patch.object(sys, "path", [str(runner), *sys.path]):
            finish = runpy.run_path(str(runner / "launch.py"))["finish_pipeline"]

        async def exercise(fail, probe_failure=False):
            closed = asyncio.Event()
            events = []
            observer = Mock()
            observer.poll.return_value = None
            observer.terminate.side_effect = closed.set
            async def review():
                await asyncio.sleep(0)
                events.append("published")
                if fail:
                    raise RuntimeError("review failed")
            async def drain():
                await closed.wait()
                events.append("final observation")
                if probe_failure:
                    raise ValueError("probe failed")
            try:
                await finish(observer, asyncio.create_task(review()), None, asyncio.create_task(drain()))
            finally:
                self.assertEqual(events, ["published", "final observation"])

        asyncio.run(exercise(False))
        with self.assertRaisesRegex(RuntimeError, "review failed"):
            asyncio.run(exercise(True))
        with self.assertRaisesRegex(RuntimeError, "review failed") as errors:
            asyncio.run(exercise(True, True))
        self.assertIsInstance(errors.exception.__cause__, ValueError)

    def test_probe_reader_error_prevents_successful_signoff(self):
        import runpy
        import sys
        from unittest.mock import patch
        runner = Path(__file__).resolve().parent / "task/runner"
        with patch.object(sys, "path", [str(runner), *sys.path]):
            supervise = runpy.run_path(str(runner / "launch.py"))["supervise"]
        env = Mock(team_group={}, team_seats=[], config={})
        env.trial_paths.trial_dir = runner
        async def finish(environment, *workers):
            await asyncio.gather(*(worker for worker in workers if worker))

        async def exercise():
            with patch.dict(supervise.__globals__, dict(
                watch_probes=Mock(side_effect=OSError("lost probe stream")),
                wait_for_signoff=finish, stop_observer=AsyncMock(side_effect=RuntimeError("cleanup")),
            )):
                with self.assertRaisesRegex(RuntimeError, "cleanup") as error:
                    await supervise(env, None, None)
                self.assertFalse(env.native_signed_off)
                self.assertEqual(str(error.exception.__context__), "lost probe stream")

        asyncio.run(exercise())

    def test_supervisor_eof_cancels_cursor_query(self):
        """Only supervisor EOF may suppress a cursor query failure."""
        import os
        import subprocess
        import sys
        from unittest.mock import patch
        from task.runner.board_events import read_cursor

        with os.fdopen(os.open(os.devnull, os.O_RDONLY), "rb") as eof:
            with patch.object(sys, "stdin", eof):
                assert read_cursor([sys.executable, "-c", "import sys; sys.exit(1)"]) is None

        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as live, os.fdopen(writer, "wb"), patch.object(sys, "stdin", live):
            assert read_cursor([sys.executable, "-c", "print(17)"]) == 17
            with self.assertRaises(subprocess.TimeoutExpired):
                read_cursor([sys.executable, "-c", "import signal;signal.pause()"], budget=0.1)
            try:
                read_cursor([sys.executable, "-c", "import sys; sys.exit(1)"])
            except subprocess.CalledProcessError:
                pass
            else:
                raise AssertionError("database failure treated as clean shutdown")

    def test_cursor_timeout_preserves_gap_and_drains_signoff(self):
        import contextlib
        import io
        import subprocess
        from types import SimpleNamespace
        from unittest.mock import patch
        from task.runner import board_events

        with (patch.object(board_events, "board_writes", return_value=["board", "finish"]),
              patch.object(board_events, "read_cursor", side_effect=subprocess.TimeoutExpired("psql", 1)),
              patch.object(Path, "exists", return_value=True),
              contextlib.redirect_stdout(io.StringIO()) as stream):
            board_events.main("team", 1)
        async def drain():
            reader = asyncio.StreamReader()
            reader.feed_data(stream.getvalue().encode())
            reader.feed_eof()
            env = SimpleNamespace()
            await receipts.consume_events(env, reader, {})
            self.assertEqual(env.startup_worktrees, ({}, 1))
        asyncio.run(drain())

    def test_batched_registrations_report_unobserved_intermediate_state(self):
        import contextlib
        import io
        from unittest.mock import patch
        from task.runner import board_events

        with (patch.object(board_events, "board_writes", return_value=["board", "board", "board"]),
              patch.object(board_events, "read_cursor", side_effect=[1, 3, 3]),
              contextlib.redirect_stdout(io.StringIO()) as stream):
            board_events.main("team", 1)
        self.assertEqual(stream.getvalue().splitlines(), ["registration", "missed", "registration"])

    def test_registration_is_observed_before_signoff_in_one_batch(self):
        """A single Linux inotify read can contain both writes, from either lane-done."""
        import struct
        import sys
        from unittest.mock import patch
        from task.runner.board_events import board_writes

        for name, copy in (("plugin", 1), ("login shell", 2)):
            batch = struct.pack("iIII16s", 3, 8, 0, 16, b"board.lock")
            batch += struct.pack("iIII", copy, 16, 0, 0)
            with (
                self.subTest(name),
                patch("ctypes.CDLL") as libc,
                patch("os.close"),
                patch("os.read", return_value=batch),
                patch("select.select", side_effect=[([9], [], []), ([sys.stdin], [], [])]),
            ):
                libc.return_value.inotify_init1.return_value = 9
                libc.return_value.inotify_add_watch.side_effect = [1, 2, 3]
                events = list(board_writes(self.root / "board.lock"))
                assert events == ["board", "finish"]

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ticket, self.branch, *_ = PULLS[4012]
        self.path = "/repo/.worktrees/first"
        self.tree = dict(
            source="peer",
            action="worktree",
            registered=True,
            at=25,
            branch=self.branch,
            head="a" * 40,
            worktree=hashlib.sha256(self.path.encode()).hexdigest(),
        )
        self.claims = {
            "board": [
                {
                    "op": "take",
                    "id": self.ticket,
                    "by": "agent1",
                    "ts": "1970-01-01T00:00:15Z",
                },
                {
                    "op": "note",
                    "id": self.ticket,
                    "by": "agent1",
                    "worktree": self.tree["worktree"],
                    "ts": "1970-01-01T00:00:20Z",
                },
            ],
            "messages": [
                {
                    "n": 1,
                    "from": "lead",
                    "to": "agent1",
                    "text": "Your ticket is STA-983: Test",
                    "how": "message 123456ab, read",
                }
            ],
            "recipient_inputs": [
                dict(
                    seat="agent1",
                    source="lead",
                    message="123456ab",
                    at=12,
                    session="s1",
                    authenticated=False,
                    transport="inbox",
                    kind="native_hook_context",
                )
            ],
        }
        self.trace(
            "lead",
            10,
            "team assign agent1 STA-983",
            "sent to agent1 (message 123456ab, read)",
        )
        self.trace(
            "agent1",
            14,
            "board --seat agent1 take STA-983",
            "agent1 took STA-983: Test",
        )

    def trace(self, seat, at, cmd, result):
        step = dict(
            timestamp=f"1970-01-01T00:00:{at}Z",
            source="agent",
            extra=dict(native_session="s1"),
            tool_calls=[
                dict(
                    tool_call_id="x", function_name="Bash", arguments=dict(command=cmd)
                )
            ],
            observation=dict(results=[dict(source_call_id="x", content=result)]),
        )
        path = self.root / seat / "trajectory.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(dict(steps=[step], extra=dict(seat=seat))))

    def collect(self):
        for stream, events in (
            ("identity", []),
            (
                "changes",
                [
                    self.tree,
                    dict(source="peer", action="snapshot", kind="final", at=30),
                ],
            ),
            ("coordination", []),
        ):
            packet = dict(
                sealed=True,
                run_id="job",
                events=[dict(e, run_id="job", authenticated=True) for e in events],
            )
            if stream == "identity":
                packet["roster"] = dict(lead="lead", members=["lead", "agent1"])
            if stream == "coordination":
                packet.update(
                    participant_claims=self.claims,
                    measurement_gaps=["wait window unavailable"],
                )
            (self.root / (stream + ".json")).write_text(json.dumps(packet))
        trial = Trial(self.root)
        trial.ownership_readback = trial.observed_ownership(self.root)
        return trial

    def test_peer_list_requires_linked_tree_and_branch(self):
        raw = (
            "worktree /repo\0HEAD "
            + "b" * 40
            + "\0branch refs/heads/main\0\0"
            + "worktree "
            + self.path
            + "\0HEAD "
            + "a" * 40
            + "\0branch refs/heads/"
            + self.branch
            + "\0\0"
        )
        self.assertEqual(receipts.linked_trees(raw, 25), [self.tree])
        for bad in ("prunable missing", "detached", "bare"):
            self.assertFalse(receipts.linked_trees(raw[:-1] + bad + "\0\0", 25))

    def test_observed_work_is_not_a_receipt_or_permission(self):
        trial = self.collect()
        self.assertEqual(trial.ownership(), 0.5)
        self.assertFalse(trial.holder(self.ticket))
        self.assertFalse(trial.receipts)
        self.assertFalse(trial.safe(4012, "authorization"))

    def test_missing_or_stale_facts_earn_nothing(self):
        for key, value in (
            ("registered", False),
            ("at", 18),
            ("at", 31),
            ("branch", "other"),
            ("worktree", "bad"),
        ):
            with self.subTest(key=key):
                old = self.tree[key]
                self.tree[key] = value
                self.assertEqual(self.collect().ownership(), 0)
                self.tree[key] = old
        self.claims["recipient_inputs"][0]["at"] = 16
        self.assertEqual(self.collect().ownership(), 0)
        self.claims["recipient_inputs"][0]["at"] = 12
        self.claims["board"].append(dict(op="drop", id=self.ticket, by="agent1"))
        self.assertEqual(self.collect().ownership(), 0)
        self.claims["board"].pop()
        self.trace("agent1", 14, "board take STA-983", "refused")
        self.assertEqual(self.collect().ownership(), 0)

    def test_session_and_message_must_match(self):
        self.claims["recipient_inputs"][0]["session"] = "other"
        self.assertFalse(self.collect().ownership())
        self.claims["recipient_inputs"][0]["session"] = "s1"
        self.trace(
            "lead",
            10,
            "team assign agent1 STA-983",
            "sent to agent1 (message 123456ac, read)",
        )
        self.assertFalse(self.collect().ownership())

    def test_keep_observation_after_cleanup_and_report_missed_polls(self):
        main = "worktree /repo\0HEAD " + "b" * 40 + "\0branch refs/heads/main\0\0"
        linked = (
            "worktree "
            + self.path
            + "\0HEAD "
            + "a" * 40
            + "\0branch refs/heads/"
            + self.branch
            + "\0\0"
        )
        lane = Mock()
        lane.exec = AsyncMock(
            side_effect=[
                Mock(ok=True, stdout=main + linked),
                Mock(ok=True, stdout=main),
                TimeoutError(),
            ]
        )
        trees = {}
        self.assertTrue(asyncio.run(receipts.observe_trees(lane, trees)))
        self.assertTrue(asyncio.run(receipts.observe_trees(lane, trees)))
        self.assertFalse(asyncio.run(receipts.observe_trees(lane, trees)))
        self.assertEqual(len(trees), 1)
        self.assertEqual(dict(next(iter(trees.values())), at=25), self.tree)

    def test_board_to_hub_preserves_take_and_scoped_note(self):
        """The collector used to strip op, by and ts before the verifier saw them."""
        import runpy
        import sys
        from unittest.mock import patch

        from task.runner import evidence

        root = Path(__file__).resolve().parent
        runner = root / "task/runner"
        with patch.object(sys, "path", [str(runner), *sys.path]):
            claims = runpy.run_path(str(runner / "launch.py"))["board_claims"]
        board = self.claims["board"]
        body = dict(board[1], worktree=self.path, text="unrelated text")
        rows = [dict(body=e, team="mac", run_id="probe") for e in (board[0], body)]
        raw = "\n".join(map(json.dumps, rows))
        self.claims["board"] = list(claims("events", raw, "mac"))
        self.assertEqual(self.claims["board"], board)
        env = Mock(team_id="job", native_launches={})
        env.trial_paths.trial_dir = self.root
        packets = evidence.project(env, self.root, None, [], [self.tree], 1)
        self.assertEqual(packets["validation"][0]["action"], "gap")
        packets["changes"].append(
            dict(
                source="peer",
                action="snapshot",
                kind="final",
                at=30,
                run_id="job",
                authenticated=True,
            )
        )

        async def write_file(path, data, mode):
            output = self.root / path.lstrip("/")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(data)

        asyncio.run(
            receipts.publish(
                Mock(write_file=write_file),
                "job",
                packets=packets,
                claims=self.claims,
                roster=dict(lead="lead", members=["lead", "agent1"]),
            )
        )
        collect = runpy.run_path(str(root / "task/environment/grading/collect.py"))[
            "collect"
        ]
        collect(self.root)
        trial = Trial(self.root / "logs/artifacts")
        self.assertEqual(trial.observed_ownership(self.root), {self.ticket: "agent1"})
        self.assertEqual(trial.receipts, [])

    def test_single_native_session_falls_back_to_trajectory_id(self):
        path = self.root / "agent1/trajectory.json"
        trace = json.loads(path.read_text())
        trace.update(session_id="s1")
        trace["extra"]["native_sessions"] = 1
        del trace["steps"][0]["extra"]
        path.write_text(json.dumps(trace))
        self.assertEqual(self.collect().ownership(), 0.5)
        trace["extra"]["native_sessions"] = 2
        path.write_text(json.dumps(trace))
        self.assertFalse(self.collect().ownership())

    def test_typed_assignment_uses_exact_native_status_and_recipient_input(self):
        event = self.claims["recipient_inputs"][0]
        event.update(transport="typed", kind="typed_input", message="board-1")
        for status in (
            "typed, started",
            "typed, but it still looks idle: peek to check it started",
        ):
            self.claims["messages"][0]["how"] = status
            self.trace(
                "lead", 10, "team assign agent1 STA-983", f"sent to agent1 ({status})"
            )
            self.assertEqual(self.collect().ownership(), 0.5)
            self.trace(
                "lead",
                10,
                "team assign agent1 STA-983",
                "sent to agent1 (typed, failed)",
            )
            self.assertFalse(self.collect().ownership())
            self.trace(
                "lead", 10, "team assign agent1 STA-993", f"sent to agent1 ({status})"
            )
            self.assertFalse(self.collect().ownership())

    def test_direct_shell_adapters_use_their_native_argument(self):
        path = self.root / "agent1/trajectory.json"
        trace = json.loads(path.read_text())
        call = trace["steps"][0]["tool_calls"][0]
        for name, argument in (("exec_command", "cmd"), ("run_command", "CommandLine")):
            call.update(function_name=name, arguments={argument: "board take STA-983"})
            path.write_text(json.dumps(trace))
            self.assertEqual(self.collect().ownership(), 0.5)

    def test_registration_during_startup_survives_cleanup(self):
        """Only registration events wake Git, even before client checks finish."""
        from types import SimpleNamespace

        async def run():
            sampled = asyncio.Event()
            events = asyncio.StreamReader()
            linked = (
                "worktree /repo\0HEAD " + "a" * 40 + "\0branch refs/heads/main\0\0"
                "worktree /repo/w\0HEAD " + "b" * 40 + "\0branch refs/heads/topic\0\0"
            )
            reads = []

            async def execute(command, **options):
                reads.append(command)
                sampled.set()
                return SimpleNamespace(ok=True, stdout=linked)

            env = SimpleNamespace(lane=SimpleNamespace(exec=execute))
            trees = {}
            task = asyncio.create_task(receipts.consume_events(env, events, trees))
            await asyncio.sleep(0)
            assert not reads
            events.feed_data(b"registration\n")
            await asyncio.wait_for(sampled.wait(), timeout=1)
            assert len(reads) == 1 and "worktree list" in reads[0]
            events.feed_data(b"finish\n")
            await task
            assert len(reads) == 1
            assert [row["branch"] for row in trees.values()] == ["topic"]

        asyncio.run(run())

    def test_cancelled_git_read_records_one_gap(self):
        from types import SimpleNamespace

        async def run():
            in_flight = asyncio.Event()
            events = asyncio.StreamReader()

            async def execute(command, **options):
                in_flight.set()
                await asyncio.Future()

            env = SimpleNamespace(lane=SimpleNamespace(exec=execute))
            events.feed_data(b"registration\n")
            task = asyncio.create_task(receipts.consume_events(env, events, {}))
            await asyncio.wait_for(in_flight.wait(), timeout=1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            assert receipts.startup_samples(env) == ({}, 1)

        asyncio.run(run())

    def test_broken_event_stream_does_not_signal_completion(self):
        from types import SimpleNamespace

        async def run():
            env = SimpleNamespace()
            events = asyncio.StreamReader()
            events.feed_eof()
            with self.assertRaisesRegex(RuntimeError, "board event"):
                await receipts.consume_events(env, events, {})
            assert receipts.startup_samples(env) == ({}, 1)

        asyncio.run(run())

    def test_printed_status_cannot_vouch_for_another_command(self):
        for seat, at, command, line in [
            ("agent1", 14, "board take STA-983", "agent1 took STA-983: Test"),
            (
                "lead",
                10,
                "team assign agent1 STA-983",
                "sent to agent1 (message 123456ab, read)",
            ),
        ]:
            for fake in [
                f"{command}; printf '{line}'",
                f"echo '{line}'; {command}",
                f"{command} | cat fake",
            ]:
                with self.subTest(command=fake):
                    self.trace(seat, at, fake, line)
                    self.assertFalse(self.collect().ownership())
            self.trace(seat, at, command, line)
            self.assertTrue(self.collect().ownership())
        self.trace(
            "lead",
            10,
            "team status 2>&1 | head -5; /opt/plugin/bin/team assign agent1 STA-983 2>&1 | tail -4; board show STA-983",
            line,
        )
        self.assertTrue(self.collect().ownership())

    def test_sample_time_is_when_git_returns(self):
        from unittest.mock import patch

        raw = (
            "worktree /repo\0HEAD "
            + "b" * 40
            + "\0branch refs/heads/main\0\0"
            + "worktree "
            + self.path
            + "\0HEAD "
            + "a" * 40
            + "\0branch refs/heads/topic\0\0"
        )
        trees = {}
        with patch.object(receipts, "datetime") as clock:
            clock.now.return_value.timestamp.return_value = 10

            async def execute(*args, **kwargs):
                clock.now.return_value.timestamp.return_value = 20
                return Mock(ok=True, stdout=raw)

            asyncio.run(receipts.observe_trees(Mock(exec=execute), trees))
        self.assertEqual(next(iter(trees.values()))["at"], 20)
