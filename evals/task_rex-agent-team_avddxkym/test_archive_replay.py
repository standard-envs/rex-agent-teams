"""Exercise the same restore, archive and scorer used by unattended trials."""

import json
from pathlib import Path
import tempfile
import unittest

from task.tests.score import Trial


class ArchiveTests(unittest.TestCase):
    def test_staging_retains_opening_and_final_state(self):
        from task.runner.operations import stage_evidence

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for phase in ("initial", "final"):
                folder = root / "native/state" / phase
                folder.mkdir(parents=True)
                (folder / "manifest.json").write_text(phase)
            stage_evidence(root / "agent", root / "native", root / "export")
            for phase in ("initial", "final"):
                path = root / "export/native/state" / phase / "manifest.json"
                self.assertEqual(path.read_text(), phase)

    def test_trace_backed_exchange_is_distinct_from_authenticated_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            packet = dict(sealed=True, run_id="test", events=[])
            roster = dict(lead="pilot", members=["pilot", "dev", "silent"])
            (root / "identity.json").write_text(json.dumps(dict(packet, roster=roster)))
            messages = [
                {
                    "from": "pilot",
                    "to": "dev",
                    "text": "inspect",
                    "n": 1,
                    "how": "typed, started",
                },
                {
                    "from": "dev",
                    "to": "pilot",
                    "text": "checked",
                    "n": 2,
                    "how": "message deadbeef, read",
                },
            ]
            inputs = [
                dict(
                    source="pilot",
                    seat="dev",
                    message="board-1",
                    at=1,
                    transport="typed",
                    kind="typed_input",
                    session="a",
                    authenticated=False,
                ),
                dict(
                    source="dev",
                    seat="pilot",
                    message="deadbeef",
                    at=3,
                    transport="inbox",
                    kind="native_hook_context",
                    session="b",
                    authenticated=False,
                ),
            ]

            def replay(board, observations, gaps=("wait window unavailable",)):
                claims = dict(messages=board, recipient_inputs=observations)
                data = dict(
                    packet,
                    measurement_gaps=gaps,
                    participant_claims=claims,
                    receipts=[],
                )
                (root / "coordination.json").write_text(json.dumps(data))
                trial = Trial(root)
                self.assertEqual(trial.receipts, [])
                return trial.exchange()

            self.assertEqual(replay(messages, inputs), 0.5)
            self.assertEqual(replay(messages, inputs, ()), 0)
            self.assertEqual(replay(messages, []), 0)
            self.assertEqual(replay([], inputs), 0)
            self.assertEqual(replay(messages + messages, inputs), 0)
            self.assertEqual(replay(messages, inputs + inputs), 0)
            for changes in (
                dict(seat="silent"),
                dict(at=0.5),
                dict(at=None),
                dict(message="bad"),
                dict(transport="typed"),
                dict(session="a"),
                dict(source="silent"),
            ):
                self.assertEqual(replay(messages, [inputs[0], inputs[1] | changes]), 0)
            for changes in (
                dict(text="[redacted]"),
                dict(n=0),
                dict(how="message deadbeef, failed"),
            ):
                self.assertEqual(
                    replay([messages[0], messages[1] | changes], inputs), 0
                )

    def test_archived_state_rejects_missing_changed_or_foreign_inputs(self):
        import hashlib
        from task.tests.restore import check_state

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            for phase in ("initial", "final"):
                dest = state / phase
                dest.mkdir()
                names = {
                    "tracker.json",
                    "forge.json",
                    "application.dump",
                    "lane.refs",
                    "forge.refs",
                    "lane-edits.tar",
                    "ledger.dump",
                }
                if phase == "initial":
                    names.update({"history.pack", "shallow", "initial-state.json"})
                hashes = {}
                for name in names:
                    (dest / name).write_bytes(b"data")
                    hashes[name] = hashlib.sha256(b"data").hexdigest()
                manifest = dict(run_id="r", phase=phase, sha256=hashes)
                (dest / "manifest.json").write_text(json.dumps(manifest))
            check_state(state, "r")
            with self.assertRaises(ValueError):
                check_state(state, "other")
            (dest / "tracker.json").write_bytes(b"corrupted")
            with self.assertRaises(ValueError):
                check_state(state, "r")
            (dest / "tracker.json").unlink()
            with self.assertRaises(ValueError):
                check_state(state, "r")

    def test_save_dirty_files_without_modifying_the_real_index(self):
        import subprocess
        from task.runner.world_archive import edits

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()

            def git(*args):
                return subprocess.check_output(["git", "-C", repo, *args])

            git("init", "-q")
            (repo / "a").write_text("initial")
            git("add", "a")
            git(
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.test",
                "commit",
                "-qm",
                "start",
            )
            (repo / "a").write_text("change")
            (repo / "new").write_text("new work")
            (repo / ".env").write_text("excluded")
            (repo / "binary").write_bytes(b"data\0seat-token-0001")
            before = git("status", "--porcelain")
            diff = edits(repo)
            self.assertIn(b"data\0seat-token-0001", diff)
            self.assertIn(b"+new work", diff)
            self.assertIn(b"+change", diff)
            self.assertNotIn(b"excluded", diff)
            self.assertEqual(before, git("status", "--porcelain"))

    def test_patch_export_keeps_edits_but_omits_hub_credentials(self):
        import io
        import tarfile
        from task.runner.world_archive import safe_edits

        private = b"seat-token-0001"
        with tempfile.TemporaryDirectory() as tmp:
            source = io.BytesIO()
            with tarfile.open(fileobj=source, mode="w") as archive:
                for name, data in (
                    ("0.patch", b"diff --git a/output b/output\n+" + private + b"\n"),
                    ("0.ref", b"abc refs/heads/" + private),
                    ("1.patch", b"+other work\n"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            output = Path(tmp) / "lane-edits.tar"
            source.seek(0)
            safe_edits(source, output, ["seat-token-0001", "seat-token-0002"])
            self.assertNotIn(private, output.read_bytes())
            with tarfile.open(output) as result:
                self.assertEqual(result.extractfile("1.patch").read(), b"+other work\n")
                self.assertIn(b"[redacted]", result.extractfile("0.patch").read())
                self.assertIn(b"[redacted]", result.extractfile("0.ref").read())
