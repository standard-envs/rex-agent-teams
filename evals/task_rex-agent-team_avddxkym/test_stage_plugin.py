"""Local launch tests. These run without a Docker daemon, a model or private inputs."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from concurrent.futures import ThreadPoolExecutor

from task.stage_plugin import manifest, stage


class PluginTests(unittest.TestCase):
    """Check fresh, repeated and conflicting plugin staging in disposable directories."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.task = Path(tmp.name)
        self.source = self.task / "environment/plugin"
        self.target = self.task / "team/plugins/rex-agent-team"
        self.source.mkdir(parents=True)
        (self.source / "launch").write_text("snapshot")
        (self.source / "launch").chmod(0o755)

    def test_repeat(self):
        stage(self.task)
        stage(self.task)
        self.assertEqual(manifest(self.target), manifest(self.source))

    def test_local_change(self):
        stage(self.task)
        (self.target / "launch").write_text("local")
        with self.assertRaises(SystemExit):
            stage(self.task)
        self.assertEqual((self.target / "launch").read_text(), "local")

    def test_simultaneous_first_launch(self):
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(stage, [self.task] * 6))
        self.assertEqual(manifest(self.target), manifest(self.source))

    def test_symlink(self):
        (self.source / "alias").symlink_to("launch")
        with self.assertRaises(SystemExit):
            stage(self.task)
        self.assertFalse(self.target.exists())
