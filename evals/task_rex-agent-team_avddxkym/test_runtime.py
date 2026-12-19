"""Run the operator installer on disposable, credential-free inputs."""

import json
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import unittest


PACKAGE = run_path(str(Path(__file__).resolve().parent / "runtime/install.py"))


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "seed"
        self.dest = Path(temp.name) / "installed"
        for name in [
            *PACKAGE["FILES"],
            "runtime-map.json",
            "inputs/board.json",
            "service/.env",
            "active.json",
            "ocr/raw.log",
        ]:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)

        def digest(name):
            return PACKAGE["digest"](self.source / name)

        (self.source / "inputs/manifest.json").write_text(
            json.dumps({"files": {"board.json": digest("inputs/board.json")}})
        )
        self.config = dict(
            inputs=str(self.source / "inputs"),
            manifest=digest("inputs/manifest.json"),
            map=str(self.source / "runtime-map.json"),
            map_sha256=digest("runtime-map.json"),
            prior_job=digest("service/prior-job.json"),
            advance=dict(sha256=digest("service/advance.pack")),
        )
        (self.source / "service/operator.json").write_text(json.dumps(self.config))

    def test_independent_install(self):
        service = PACKAGE["install"](self.source, self.dest)
        self.assertTrue(service.samefile(self.dest / "live"))
        config = json.loads((service / "operator.json").read_text())
        self.assertEqual(Path(config["inputs"]), self.dest / "inputs")
        self.assertEqual(Path(config["map"]), self.dest / "runtime-map.json")
        for rel in ["service/.env", "active.json", "ocr/raw.log"]:
            self.assertFalse((self.dest / rel).exists())
        for rel in PACKAGE["CHANGES"]:
            self.assertEqual(
                (self.dest / rel).read_bytes(), (PACKAGE["OVERLAY"] / rel).read_bytes()
            )
        with self.assertRaises(FileExistsError):
            PACKAGE["install"](self.source, self.dest)

    def test_changed_fixture_never_published(self):
        (self.source / "inputs/board.json").write_text("changed")
        with self.assertRaises(ValueError):
            PACKAGE["install"](self.source, self.dest)
        self.assertFalse(self.dest.exists())
