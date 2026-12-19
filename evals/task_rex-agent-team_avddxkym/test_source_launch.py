"""A fresh task must derive its opening and paid launcher from checked-in sources."""

import hashlib
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


class SourceLaunch(TestCase):
    def test_missing_operator_archive_is_not_a_requirement(self):
        import run_team

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(run_team, "HERE", Path(folder)),
            patch.object(
                run_team, "runtime", side_effect=RuntimeError("reached setup")
            ),
        ):
            (Path(folder) / ".env").touch()
            with self.assertRaisesRegex(RuntimeError, "reached setup"):
                run_team.main("pin", ["--setup"])

    def test_pack_identity_checks_git_objects_even_after_repacking(self):
        from task.bootstrap import check_pack

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "--bare", "-q", tmp], check=True)

            def git(*args, data=None):
                return subprocess.check_output(["git", "-C", tmp, *args], input=data)

            objects = [
                git("hash-object", "-w", "--stdin", data=x) for x in (b"base", b"pr")
            ]
            expected = hashlib.sha256(b"".join(sorted(objects))).hexdigest()
            pack = root / "history.pack"
            for order in (objects, objects[::-1], objects[:1]):
                pack.write_bytes(git("pack-objects", "--stdout", data=b"".join(order)))
                self.assertEqual(check_pack(pack, expected), len(order) == 2)

    def test_tampered_board_is_not_overwritten(self):
        from task.bootstrap import install

        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "board.json"
            board.write_text("local edit")
            with self.assertRaisesRegex(ValueError, "board.json"):
                install(board, "0" * 64, lambda path: self.fail("should not download"))
            self.assertEqual(board.read_text(), "local edit")

    def test_clean_source_runtime(self):
        from run_team import service_directory

        folder = service_directory()
        self.assertTrue(folder.is_relative_to(ROOT / "task"))
        self.assertTrue((folder / "tts_services.py").is_file())

    def test_pi_proxy_finds_the_lane_default_beside_installed_bin(self):
        from task.build import lane_context

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lane_context(root)
            recipe = (root / "lane.dockerfile").read_text()
            settings = "home/.pi/agent/settings.json"
            self.assertTrue((root / settings).is_file())
            self.assertIn(
                f"{settings} /home/agent/.local/{settings}",
                recipe.split("FROM lane AS check")[0],
            )

    def test_preflight_requires_harbor_handoff_even_on_exit_zero(self):
        import json
        from run_team import check_preflight

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            trial = root / "task__example"
            trial.mkdir()
            for error, marker in [
                (None, False),
                ({"exception_type": "Failure"}, True),
                (None, True),
            ]:
                (trial / "result.json").write_text(
                    json.dumps(
                        {
                            "exception_info": error,
                            "agent_result": {"metadata": {"preflight": marker}},
                        }
                    )
                )
                if error or not marker:
                    with self.assertRaises(SystemExit):
                        check_preflight(root)
                else:
                    with self.assertRaises(SystemExit):
                        check_preflight(root)
                    archive = trial / "artifacts/tmp/rex_final.tar.gz"
                    archive.parent.mkdir(parents=True)
                    archive.write_bytes(b"data")
                    check_preflight(root)

    def test_private_git_sources_stay_in_operator_settings(self):
        import json
        import run_team

        spec = json.loads((ROOT / "task/environment/sources.json").read_text())
        self.assertNotIn("capture", spec)
        self.assertNotIn("repository", spec["harbor"])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(run_team, "HERE", Path(tmp)),
            patch.dict(run_team.os.environ, {}, clear=True),
        ):
            (Path(tmp) / ".env").write_text(
                "REX_CAPTURE_GIT_URL=https://github.com/example/capture\nHARBOR_GIT_URL=https://github.com/example/harbor\nLANE_PROXY_KEY=local\n"
            )
            env = run_team.source_env()
            self.assertEqual(
                env["REX_CAPTURE_GIT_URL"], "https://github.com/example/capture"
            )
            self.assertEqual(env["HARBOR_GIT_URL"], "https://github.com/example/harbor")
            self.assertNotIn("LANE_PROXY_KEY", env)
            self.assertNotIn("REX_CAPTURE_GIT_URL", run_team.harbor_env(""))
