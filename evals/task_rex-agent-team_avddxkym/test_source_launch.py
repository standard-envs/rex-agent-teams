"""A fresh task must derive its opening and paid launcher from checked-in sources."""

import hashlib
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


class SourceLaunch(TestCase):
    def test_dead_api_distinguishes_docker_oom_from_other_failures(self):
        from task.application import wait_for_api

        for state in (b"true", b"false"):
            failure = subprocess.CalledProcessError(1, "docker exec")
            with self.subTest(state=state), patch("subprocess.check_output",
                    side_effect=[failure, state]):
                if state == b"true":
                    with self.assertRaisesRegex(RuntimeError, "out of memory"):
                        wait_for_api("trial-forge")
                else:
                    with self.assertRaises(subprocess.CalledProcessError) as raised:
                        wait_for_api("trial-forge")
                    self.assertIs(raised.exception, failure)

    def test_replay_rejects_unknown_judge_mode_before_creating_output(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "out"
            result = subprocess.run(["bash", str(ROOT / "task/replay_checks.sh"), __file__, str(output)],
                                    capture_output=True, env={"REPLAY_JUDGE": "diagnositc", "PATH": "/bin:/usr/bin"})
            self.assertIn(b"Unsupported replay judge mode", result.stderr)
            self.assertFalse(output.exists())

    def test_unset_diagnostic_route_has_configuration_error(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "out"
            result = subprocess.run(["bash", str(ROOT / "task/replay_checks.sh"), __file__, str(output)],
                                    capture_output=True, env={"REPLAY_JUDGE": "diagnostic", "PATH": "/bin:/usr/bin"})
            self.assertIn(b"Unsupported diagnostic judge route", result.stderr)

    def test_probe_platform_matches_the_selected_image(self):
        from types import SimpleNamespace
        from task.runner import probes

        def fake(*args):
            if args[:2] == ("image", "inspect"):
                return b"linux/arm64\n"
            self.assertEqual(args[args.index("--platform") + 1], "linux/arm64")
            raise RuntimeError("checked platform")
        with patch.object(probes, "docker", fake), self.assertRaisesRegex(RuntimeError, "checked platform"):
            probes.run_group(SimpleNamespace(image="service-id"),
                             dict(ticket="STA-983", head="a"*40, base="b"*40), "writer", None)

    def test_agy_replay_uses_the_configured_gemini_gateway(self):
        import os

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            docker = root / "docker"
            docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            docker.chmod(0o755)
            archive = root / "trial.tar.gz"
            archive.touch()
            args = subprocess.check_output(
                ["bash", ROOT / "task/replay_checks.sh", archive, root / "result"],
                env=dict(PATH=folder + os.pathsep + os.defpath, REPLAY_JUDGE="diagnostic",
                         REWARDKIT_JUDGE="agy", GOOGLE_GEMINI_BASE_URL="https://gateway.invalid"),
                text=True,
            ).splitlines()
            forwarded = {args[i+1] for i, arg in enumerate(args) if arg == "-e"}
            self.assertTrue({"REWARDKIT_JUDGE_EFFORT", "REWARDKIT_REASONING_EFFORT", "AGY_MODEL_EFFORT"} <= forwarded)
            self.assertNotIn("CODEX_MODEL_EFFORT", forwarded)
            self.assertIn("GEMINI_API_KEY", forwarded)
            self.assertIn("GOOGLE_GEMINI_BASE_URL", forwarded)
            self.assertNotIn("OPENAI_API_KEY", forwarded)
            args = subprocess.check_output(
                ["bash", ROOT / "task/replay_checks.sh", archive, root / "claude"],
                env=dict(PATH=folder + os.pathsep + os.defpath, REPLAY_JUDGE="diagnostic",
                         REWARDKIT_JUDGE="claude-code", CLAUDE_CODE_OAUTH_TOKEN="example"),
                text=True,
            ).splitlines()
            self.assertIn("CLAUDE_CODE_MODEL_EFFORT", args)
            self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", args)
            self.assertNotIn("example", args)
            self.assertNotIn("GEMINI_API_KEY", args)

            args = subprocess.check_output(
                ["bash", ROOT / "task/replay_checks.sh", archive, root / "codex"],
                env=dict(PATH=folder + os.pathsep + os.defpath, REPLAY_JUDGE="diagnostic",
                         REWARDKIT_JUDGE="codex", CODEX_AUTH_JSON="example"),
                text=True,
            ).splitlines()
            self.assertIn("CODEX_MODEL_EFFORT", args)
            self.assertIn("CODEX_AUTH_JSON", args)
            self.assertIn("CODEX_AUTH_JSON_B64", args)
            self.assertNotIn("ANTHROPIC_AUTH_TOKEN", args)
            self.assertNotIn("example", args)

    def test_harbor_and_rewardkit_follow_the_same_fork_head(self):
        import os
        import run_team

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            url = "https://example.test/harbor"
            root = Path(folder)
            lines = (ROOT / "requirements.lock").read_text().splitlines()
            pin = next(line for line in lines if line.startswith("team-harness @")).split("@")[-1]
            (root / "requirements.lock").write_text("\n".join(lines))
            path = root / ".env"
            path.write_text(f"HARBOR_GIT_URL={url}\nTEAM_HARNESS_GIT_URL=https://example.test/team\n")
            tip = "a" * 40
            with (
                patch.object(run_team, "HERE", root),
                patch.object(run_team.shutil, "which", return_value="uv"),
                patch.object(subprocess, "check_output", return_value=tip + "\tHEAD\n") as lookup,
                patch.object(subprocess, "run") as run,
            ):
                with patch.object(run_team, "prepare_verifier") as prepare:
                    run_team.runtime(pin, path, grading=True)
                    prepare.assert_called_once_with(url, tip)
            self.assertEqual(lookup.call_args.args[0], ["git", "ls-remote", "--exit-code", url, "HEAD"])
            env = run.call_args.kwargs["env"]
            resolved = [line.replace("${HARBOR_REVISION}", env["HARBOR_REVISION"]) for line in lines]
            self.assertIn("harbor @ git+${HARBOR_GIT_URL}@" + tip, resolved)
            self.assertIn("harbor-rewardkit @ git+${HARBOR_GIT_URL}@" + tip + "#subdirectory=packages/rewardkit", resolved)

    def test_private_grader_uses_the_installed_host_revision(self):
        import importlib.metadata
        import json
        import run_team
        from unittest.mock import Mock

        def installed(revision):
            return Mock(read_text=lambda name: json.dumps(dict(
                url="https://example.test/harbor", vcs_info=dict(vcs="git", commit_id=revision)
            )))

        with patch.object(importlib.metadata, "distribution") as metadata, patch.object(
            run_team, "prepare_verifier", return_value="grader:one"
        ) as prepare:
            run_team.runtime("local", ROOT / ".env", grading=False)
            metadata.assert_not_called()
            metadata.side_effect = [installed("a"*40), installed("a"*40)]
            _, image = run_team.runtime("local", ROOT / ".env", grading=True)
            prepare.assert_called_once_with("https://example.test/harbor", "a"*40)
            self.assertEqual(image, "grader:one")
            metadata.side_effect = [installed("a"*40), installed("b"*40)]
            with self.assertRaisesRegex(SystemExit, "Harbor"):
                run_team.runtime("local", ROOT / ".env", grading=True)

    def test_same_recipe_cannot_retarget_a_launched_verifier(self):
        import run_team

        tip = "a" * 40
        ids = iter(["sha256:" + letter * 64 for letter in "bc"])
        tags = {}
        def docker(cmd, **kwargs):
            if cmd[1] == "tag":
                tags[cmd[-1]] = cmd[-2]
                return subprocess.CompletedProcess(cmd, 0)
            stamp = tip + " " + run_team.grader_recipe_digest()
            if ".Id" in cmd[-2]:
                stamp += " " + next(ids)
            return subprocess.CompletedProcess(cmd, 0, stdout=stamp)

        with patch.object(subprocess, "run", side_effect=docker):
            first, second = [run_team.prepare_verifier("https://example.test/fork", tip) for _ in range(2)]
        self.assertNotEqual(first, second)
        self.assertEqual(tags[first], "sha256:" + "b" * 64)
        self.assertEqual(tags[second], "sha256:" + "c" * 64)

    def test_two_launches_build_against_distinct_verifier_images(self):
        import run_team

        def cached(cmd, **kwargs):
            if cmd[:3] == ["docker", "image", "inspect"]:
                revision = cmd[-1].split(":")[1].split("-")[0]
                return subprocess.CompletedProcess(cmd, 0, stdout=revision+" "+run_team.grader_recipe_digest()+" sha256:"+"c"*64)
            return subprocess.CompletedProcess(cmd, 0)

        with patch.object(subprocess, "run", side_effect=cached):
            first, second = [run_team.prepare_verifier("https://example.test/fork", r*40) for r in "ab"]
        self.assertNotEqual(first, second)
        self.assertIn("a"*40, first)
        self.assertIn("b"*40, second)
        self.assertIn("FROM ${REX_GRADER_IMAGE}", (ROOT / "task/tests/Dockerfile").read_text())
        self.assertIn("REX_GRADER_IMAGE:", (ROOT / "task/tests/docker-compose.yaml").read_text())

    def test_verifier_tracks_the_resolved_fork_and_skips_current_wheel(self):
        import run_team

        tip = "a" * 40
        url = "https://example.test/fork"
        stamp = tip + " " + run_team.grader_recipe_digest() + " sha256:" + "c" * 64
        with (
            patch.object(run_team, "build_verifier") as build,
            patch.object(subprocess, "run") as inspect,
        ):
            inspect.return_value = subprocess.CompletedProcess([], 0, stdout=stamp + "\n")
            run_team.prepare_verifier(url, tip)
            build.assert_not_called()
            for stale in [subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0, stdout="b" * 40)]:
                inspect.side_effect = [stale, subprocess.CompletedProcess([], 0, stdout=stamp), subprocess.CompletedProcess([], 0)]
                run_team.prepare_verifier(url, tip)
                self.assertEqual(build.call_args.args[:2], (url, tip))
            inspect.side_effect = [stale, stale]
            with self.assertRaisesRegex(SystemExit, "verifier"):
                run_team.prepare_verifier(url, tip)

    def test_grader_recipe_identifies_both_cli_releases_and_supports_rex_scripts(self):
        import re

        recipe = (ROOT / "task/environment/grader/Dockerfile").read_text()
        runtime = re.search(r"^FROM python:(\d+)\.(\d+)", recipe, re.M)
        self.assertGreaterEqual(tuple(map(int, runtime.groups())), (3, 14))
        for cli in ("@anthropic-ai/claude-code", "@openai/codex"):
            self.assertRegex(recipe, re.escape(cli) + r"@\d+\.\d+\.\d+\s")

    def test_grader_context_only_has_the_recipe_and_the_built_wheel(self):
        import run_team

        commands = []
        def invoke(cmd, **kwargs):
            commands.append(cmd)
            if cmd[:2] == ["uv", "build"]:
                self.assertFalse({"GH_TOKEN", "SSH_AUTH_SOCK", "DOCKER_HOST", "GIT_CONFIG_COUNT"} & kwargs["env"].keys())
                self.assertEqual(kwargs["cwd"].parts[-2:], ("packages", "rewardkit"))
                vendor = Path(cmd[-1])
                vendor.mkdir()
                (vendor / "harbor_rewardkit-test.whl").touch()
            if cmd[:2] == ["docker", "build"]:
                context = Path(cmd[-1])
                self.assertEqual({str(p.relative_to(context)) for p in context.rglob("*") if p.is_file()},
                                 {"Dockerfile", "vendor/harbor_rewardkit-test.whl"})

        with patch.object(subprocess, "run", invoke):
            run_team.build_verifier("https://example.test/harbor", "a" * 40, "grader:local",
                                    {"GH_TOKEN": "fake", "SSH_AUTH_SOCK": "fake", "DOCKER_HOST": "fake"})
        self.assertEqual(commands[1][-1], "a" * 40)
        self.assertEqual(commands[-1][:2], ["docker", "build"])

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
                    with self.assertRaises(SystemExit):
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

    def test_only_confirmed_candidates_run_once_and_stay_in_the_trial(self):
        from task.runner.probes import pending

        row = dict(
            lane="run",
            head="a" * 40,
            base="b" * 40,
            main="b" * 40,
            api="a" * 40,
            ticket="STA-993",
            ancestor=True,
            pr=42,
            state="OPEN",
        )
        bad = [
            dict(row, **change)
            for change in (
                dict(api="c" * 40),
                dict(main="f" * 40),
                dict(ancestor=False),
                dict(lane="other"),
                dict(head="../", api="../"),
            )
        ]
        seen = set()
        jobs = list(pending([*bad, row, row], "run", seen))
        self.assertEqual(jobs, [row])
        self.assertEqual(list(pending([row], "run", seen)), [])

    def test_preflight_docker_env_without_credentials(self):
        import run_team

        docker = dict(
            DOCKER_CONTEXT="remote",
            DOCKER_CONFIG="/docker",
            DOCKER_TLS_VERIFY="1",
            DOCKER_CERT_PATH="/certs",
            DOCKER_HOST="tcp://host",
        )
        with patch.dict(
            run_team.os.environ,
            dict(docker, TEAM_MODEL_UPSTREAM_KEY="secret", REWARDKIT_JUDGE="other"),
            clear=True,
        ):
            env = run_team.preflight_env()
            for key, value in docker.items():
                self.assertEqual(env[key], value)
            self.assertNotIn("TEAM_MODEL_UPSTREAM_KEY", env)
            self.assertNotIn("REWARDKIT_JUDGE", env)

    def test_direct_seats_without_review_credentials_stop_before_build(self):
        import run_team

        with (
            patch.object(
                run_team,
                "configure",
                return_value=(
                    "",
                    "",
                    {"user": {"base": "https://test", "auth": "oauth"}},
                    {},
                ),
            ),
            patch.object(
                run_team, "runtime", side_effect=AssertionError("started Harbor")
            ),
            patch.dict(run_team.os.environ, {}, clear=True),
        ):
            with self.assertRaisesRegex(SystemExit, "Open Code Review"):
                run_team.main("pin", [])

    def test_completed_probe_reaches_grader_for_matching_revision_only(self):
        import asyncio
        import json
        import runpy
        from types import SimpleNamespace
        import sys
        from task.runner import evidence, receipts, probes

        score = runpy.run_path(str(ROOT / "task/tests/score.py"))
        collect = runpy.run_path(str(ROOT / "task/environment/grading/collect.py"))[
            "collect"
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(sys, "path", [str(ROOT / "task/runner"), *sys.path]),
        ):
            root = Path(tmp).resolve()
            native = root / "native"
            logs = root / "agent"
            native.mkdir()
            logs.mkdir()
            row = dict(
                lane="lane",
                pr=4019,
                branch=score["PULLS"][4019][1],
                ticket="STA-993",
                state="OPEN",
                at=1,
                base="b" * 40,
                main="b" * 40,
                api="a" * 40,
                remote="a" * 40,
                head="a" * 40,
                ancestor=True,
            )
            (native / "peer-observations.jsonl").write_text(json.dumps(row) + "\n")

            class Hub:
                async def write_file(self, path, data, mode):
                    target = root / path.lstrip("/")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)

            def group(watcher, sample, name, log):
                if name != "nat":
                    raise RuntimeError("unavailable")
                return [
                    dict(
                        source="probe",
                        action="case",
                        ticket=sample["ticket"],
                        base=sample["base"],
                        head=sample["head"],
                        checkout=sample["head"],
                        job="one",
                        name="catalog_015F",
                        exit=0,
                        skipped=False,
                        result="success",
                        at=2,
                    )
                ]

            watcher = SimpleNamespace(
                world=["lane"],
                stopping=SimpleNamespace(is_set=lambda: True),
                events=lambda run: [],
                snapshots=lambda run: [
                    dict(
                        row,
                        kind="final",
                        source="peer",
                        action="snapshot",
                        authenticated=True,
                        run_id=run,
                    )
                ],
                opening={"4019": {"head": row["branch"], "issue": row["ticket"]}},
            )
            env = SimpleNamespace(
                team_id="trial",
                lane=SimpleNamespace(id="lane"),
                trial_paths=SimpleNamespace(trial_dir=root),
                native_launches={},
            )
            with patch.object(probes, "run_group", group):
                probes.watch(watcher, native)
            # A late head may have no error marker at all when the worker stops.
            next(native.glob("probes/*/project.error")).unlink()
            (native / "peer-gaps.jsonl").write_text(json.dumps(dict(lane="lane", pr=4019, reason="snapshot"))+"\n")
            packets = evidence.project(env, logs, watcher, [])
            asyncio.run(receipts.publish(Hub(), "trial", packets=packets))
            collect(root)
            trial = score["Trial"](root / "logs/artifacts")
            self.assertEqual(trial.probes("nat", 4019), 1 / 8)
            gaps = trial.rows("observer/gap")
            self.assertEqual(len(gaps), 4)
            self.assertTrue(any("snapshot" in g["reason"] and "4019" in g["reason"] for g in gaps))
            self.assertFalse(trial.probes("nat", 4012))
