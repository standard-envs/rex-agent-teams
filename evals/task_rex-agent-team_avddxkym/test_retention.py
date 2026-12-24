"""Check the local Harbor launch and the Rex lifecycle without billing any seats."""

import asyncio
import os
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from task import run_team


class Retention(unittest.TestCase):
    def test_local_job_keeps_both_team_and_docker_verifier(self):
        with (
            patch.object(
                run_team,
                "configure",
                return_value=("https://proxy.test", "key", {}, {}),
            ),
            patch.object(run_team, "runtime", return_value="python"),
            patch.object(run_team, "build_source", return_value={}),
            patch.dict(os.environ, {"REWARDKIT_JUDGE": "claude-code"}, clear=True),
            patch.object(os, "execve") as execute,
        ):
            run_team.main([])
            args = execute.call_args.args[1]
            self.assertEqual(args.count("--yes"), 1)
            self.assertNotIn("REX_GRADER_IMAGE", execute.call_args.args[2])
            run_team.main(["--job-name", "custom"])
            self.assertNotIn("--yes", execute.call_args.args[1])
        self.assertIn("--no-delete", args)
        self.assertNotIn("--delete", args)
        self.assertIn(("--ek", "keep_containers=true"), list(zip(args, args[1:])))

    def test_shutdown_stops_readers_and_seals_hub_without_removing_the_world(self):
        class Base:
            def __init__(self, **kwargs):
                self._ledger = Mock()
                self.hub = SimpleNamespace(sandbox=SimpleNamespace(id="hub", owner="hub_net"))
                self.lane = SimpleNamespace(id="lane", owner="lane_net")
                self.seal = AsyncMock()
                self.sidecar = "forge"

            async def stop(self, delete):
                if delete:
                    await self._delete_all()

            async def _delete_all(self):
                raise AssertionError("deleted the team")

        runner = Path(__file__).parent / "task/runner"
        with (
            patch.object(sys, "path", [str(runner), *sys.path]),
            patch.dict(
                sys.modules,
                {
                    "team_harness.harbor": SimpleNamespace(
                        TeamAgent=object, TeamEnvironment=Base
                    ),
                    "team_harness.harbor.environment": SimpleNamespace(
                        to_team_policy=object
                    ),
                    "team_harness.sandbox": SimpleNamespace(
                        SandboxSpec=object
                    ),
                },
            ),
        ):
            module = runpy.run_path(str(runner / "tts_services.py"))
        with patch.object(
            module["world"], "docker"
        ) as docker:
            for failure in (False, True):
                env = module["TeamEnvironment"](keep_containers=True)
                env.observers.append(Mock())
                env.observers[0].poll.return_value = None
                reader = env.observers[0]
                # Team Harness calls _delete_all directly on failed startup.
                asyncio.run(env._delete_all() if failure else env.stop(delete=False))
                env.seal.assert_awaited_once()
                reader.terminate.assert_called_once()
                reader.wait.assert_called_once()
                self.assertEqual(env.sidecar, "forge")
                self.assertEqual(env._ledger.call_args.kwargs["event"], "retained")
                self.assertIsNone(env._ledger.call_args.kwargs["enter"])
                docker.assert_called_once_with("stop", "forge", "lane", "lane_net", "hub", "hub_net")
                docker.reset_mock()
