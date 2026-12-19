"""Exercise replay packaging without reading real captures or calling Docker."""

import hashlib
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
PACKAGE = runpy.run_path(str(ROOT / "runtime/package.py"))
RESTORE = runpy.run_path(str(ROOT / "runtime/restore.py"))
MEMBER = RESTORE["INSTALL"]["member"]


class PackageTests(unittest.TestCase):
    """Require an exact, portable input set and avoid overwriting unrelated images."""

    def test_paths(self):
        for path, expected in [
            ("inputs/board.json", "data/board.json"),
            ("history/jobs.json", "data/history/jobs.json"),
            ("service/advance.pack", "data/service/advance.pack"),
            ("service/forge.sh", "setup/service/forge.sh"),
        ]:
            self.assertEqual(MEMBER(path), Path(expected))
        for path in ("", "../secret", "/tmp/job", "inputs/../../board", "./file"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                MEMBER(path)

    def test_publish_rejects_aliases(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                PACKAGE["publish"](
                    Path(tmp), {"files": {"inputs/state.json": "", "state.json": ""}}
                )

    def test_manifest_requires_exact_capture(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "board.json"
            expected = {"board.json": hashlib.sha256(b"start").hexdigest()}
            seed.write_bytes(b"start")
            RESTORE["verify"](root, expected)
            seed.write_bytes(b"end")
            with self.assertRaises(ValueError):
                RESTORE["verify"](root, expected)
            seed.unlink()
            with self.assertRaises(ValueError):
                RESTORE["verify"](root, expected)
            seed.symlink_to(root.parent / "outside")
            with self.assertRaises(ValueError):
                RESTORE["verify"](root, expected)

    def test_image_collisions_fail_before_load(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "images").mkdir()
            (root / "images/replay.tar").write_bytes(b"data")
            lock = {
                "archive": {
                    "tags": {"app:v1": "id1"},
                    "sha256": hashlib.sha256(b"data").hexdigest(),
                }
            }
            with (
                patch.dict(RESTORE["require_images"].__globals__, ASSETS=root),
                patch("subprocess.check_output", return_value="app:v1 id2\n"),
                patch("subprocess.run") as run,
                self.assertRaisesRegex(ValueError, "unrelated"),
            ):
                RESTORE["require_images"](lock)
            run.assert_not_called()

    def test_manifest_describes_separate_inputs(self):
        env = ROOT / "task/environment"
        lock = json.loads((env / "replay.json").read_text())
        self.assertEqual(
            len({MEMBER(name) for name in lock["files"]}), len(lock["files"])
        )
        self.assertIn("inputs/board.json", lock["files"])
        self.assertIn("inputs/history.pack", lock["files"])
        self.assertIn("service/provision.sh", lock["files"])
        for name in RESTORE["INSTALL"]["CHANGES"]:
            self.assertEqual(
                RESTORE["digest"](ROOT / "runtime/overlay" / name), lock["files"][name]
            )
        self.assertEqual(
            set(lock["archive"]["tags"].values()),
            {item["id"] for item in lock["images"].values()},
        )
        self.assertTrue(
            {"data/", "setup/", "images/"}
            <= set((env / ".dockerignore").read_text().splitlines())
        )
