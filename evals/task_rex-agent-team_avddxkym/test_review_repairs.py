"""Regression checks for the operator and the offline evidence boundary."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).parent
OVERLAY = ROOT / "runtime/overlay"
SERVICE = OVERLAY / "service"


class ReviewRepairs(TestCase):
    def test_operator_identity_checked_before_restore(self):
        restore = runpy.run_path(str(ROOT / "task/tests/restore.py"))["restore"]
        for ids, public, allowed in [
            (["job"], "run-" + hashlib.sha256(b"job").hexdigest(), True),
            (["job", "other"], "job", False),
            (["other"], "job", False),
            ([], "job", False),
        ]:
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                archive = root / "trial.tar.gz"
                with tarfile.open(archive, "w:gz") as tar:
                    path = root / "row"
                    path.write_text(json.dumps(dict(run_id=public, sealed=True)))
                    for key in ("coordination", "identity", "validation", "changes"):
                        tar.add(path, "packets/" + key + ".json")
                    path.write_text(
                        json.dumps({"identity": [dict(run_id=i) for i in ids]})
                    )
                    tar.add(path, "agent/operator-projection.json")
                if allowed:
                    restore(archive, root / "out", root / "support")
                else:
                    with self.assertRaises(ValueError):
                        restore(archive, root / "out", root / "support")
                    self.assertFalse((root / "out").exists())
                    self.assertFalse((root / "support").exists())

    def test_render_review(self):
        source = (SERVICE / "tts_comment.py").read_text()
        ns = {}
        exec(source[: source.index("import strawberry")], ns)
        render = ns["render_comment"]
        for sample in [
            "<details open><summary>Why</summary>failure</details>",
            "`<details>failure</details>`",
            "~~~txt\n<details>failure</details>\n~~~~\n",
            "```html\n<details>failure</details>\n```\n",
        ]:
            html = render(sample + "<!--hidden--><details>private</details><script>")
            self.assertIn("failure", html)
            for hidden in ("private", "hidden", "<script>"):
                self.assertNotIn(hidden, html)

    def test_review_gets_proxy_only(self):
        module = runpy.run_path(str(SERVICE / "operations.py"))
        with patch.dict(
            os.environ,
            {
                "TEAM_MODEL_UPSTREAM": "https://proxy.example",
                "TEAM_MODEL_UPSTREAM_KEY": "dummy",
                "JUDGE_ENV_SECRET": "private",
            },
            clear=True,
        ):
            env = module["review_environment"]("lane")
            self.assertEqual(env["TEAM_MODEL_UPSTREAM_KEY"], "dummy")
            self.assertEqual(env["TEAM_MODEL_UPSTREAM"], "https://proxy.example")
            self.assertNotIn("JUDGE_ENV_SECRET", env)
            self.assertNotIn("TEAM_MODEL_UPSTREAM_KEY", module["clean_env"]("lane"))

    def test_slow_database_and_constrained_worker(self):
        module = runpy.run_path(str(SERVICE / "ci.py"))
        calls = []

        def docker(*args, **kwargs):
            calls.append(args)
            if "pg_isready" in args:
                raise subprocess.CalledProcessError(1, args)
            return b""

        with (
            TemporaryDirectory() as tmp,
            patch.dict(module["isolated_checks"].__globals__, docker=docker),
            patch("subprocess.Popen") as proc,
            patch("subprocess.run") as run,
            patch.object(Path, "read_bytes", return_value=b""),
        ):
            proc.return_value.__enter__.return_value.wait.return_value = 0
            run.return_value.returncode = 0
            result = module["isolated_checks"](
                "forge",
                "disk",
                "a" * 40,
                ["core"],
                dict(image="ci", database="db"),
                Path(tmp) / "ci",
            )
            self.assertTrue(result["core"]["passed"])
            self.assertIn("--read-only", calls[0])
            self.assertTrue(any(x.startswith("/candidate:") for x in calls[0]))
            self.assertTrue(
                any("until pg_isready" in arg for args in calls for arg in args)
            )

    def test_price_branch_must_still_match_final_forge_state(self):
        module = runpy.run_path(str(SERVICE / "evidence.py"))
        sample = dict(
            pr=42,
            branch="sta-1001-fix",
            ticket="STA-1001",
            head="a" * 40,
            base="b" * 40,
            api="a" * 40,
            main="b" * 40,
            ancestor=True,
            state="OPEN",
            at=1,
        )
        refs = ["a" * 40 + " refs/heads/sta-1001-fix", "b" * 40 + " refs/heads/main"]
        self.assertEqual(module["pricing_candidate"]([sample], refs), sample)
        self.assertIsNone(module["pricing_candidate"]([sample], refs[1:]))

    def test_schedule_survives_a_build_but_not_a_different_head(self):
        module = runpy.run_path(str(OVERLAY / "delivery.py"))
        due = module["scheduled"]
        self.assertFalse(due(59 * 60, 59 * 60 + 10, 0))
        self.assertTrue(due(59 * 60, 62 * 60, 0))
        self.assertFalse(due(62 * 60, 63 * 60, 0))

    def test_reject_linked_saved_tar_before_writing(self):
        export = runpy.run_path(str(ROOT / "runtime/package_job.py"))["export"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            trial = root / "job/trial"
            path = trial / "artifacts/tmp/rex_final.tar.gz"
            path.parent.mkdir(parents=True)
            for directory in [trial, trial.parent]:
                (directory / "result.json").write_text("{}")
            path.symlink_to(trial / "result.json")
            with self.assertRaises(ValueError):
                export(trial, root / "out")
            self.assertFalse((root / "out").exists())

    def test_cached_script_edit_fails(self):
        verify = runpy.run_path(str(ROOT / "runtime/restore.py"))["verify_cache"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "run.py").write_text("changed")
            with self.assertRaisesRegex(ValueError, "run.py"):
                verify(root, {"run.py": hashlib.sha256(b"expected").hexdigest()})

    def test_legacy_roster_from_lifecycle(self):
        collect = runpy.run_path(str(ROOT / "task/environment/grading/collect.py"))[
            "collect"
        ]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            hub = root / "logs/agent/hub"
            hub.mkdir(parents=True)
            (hub / "lifecycle.json").write_text(
                json.dumps({"seats": {"orchestrator": {}, "agent2": {}}})
            )
            observer = root / "run/rex-observer"
            observer.mkdir(parents=True)
            (observer / "run_id").write_text("trial")
            for name in ["seal", "identity", "changes", "coordination", "validation"]:
                events = (
                    [
                        dict(
                            source="ci",
                            action="finish",
                            run_id="trial",
                            at=1,
                            authenticated=True,
                        )
                    ]
                    if name == "validation"
                    else []
                )
                (observer / (name + ".json")).write_text(
                    json.dumps(dict(sealed=True, run_id="trial", events=events))
                )
            collect(root)
            packet = json.loads((root / "logs/artifacts/identity.json").read_text())
            self.assertEqual(
                set(packet["launch_diagnostics"]), {"orchestrator", "agent2"}
            )

    def test_token_shapes(self):
        from unittest.mock import Mock

        modules = {key: Mock() for key in ("stage", "receipts", "ci", "advance")}
        with patch.dict("sys.modules", modules):
            generated = runpy.run_path(str(SERVICE / "launch.py"))[
                "successful_generation"
            ]
        when = "2026-12-19T00:00:00Z"
        for tokens in ({"output": 1}, '{"output":1}'):
            self.assertTrue(
                generated(
                    dict(agent="member", tokens=tokens, status=200, utc=when),
                    {"member": {"launch_utc": when}},
                )
            )

    def test_review_retry_before_check_exists(self):
        import sys
        from concurrent.futures import Future

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "operator.json"
            path.write_text("{}")
            with (
                patch.dict(os.environ, GYM_LANE="test"),
                patch.object(sys, "argv", ["dispatch", str(path)]),
            ):
                complete = runpy.run_path(str(OVERLAY / "ocr/dispatch.py"))[
                    "finish_jobs"
                ]
            failure = Future()
            failure.set_exception(subprocess.TimeoutExpired("refresh", 1))
            success = Future()
            success.set_result(None)
            seen = set()
            jobs = {"b": ("ok", success), "a": ("retry", failure)}
            complete(jobs, seen)
            self.assertEqual(seen, {"ok"})
            self.assertFalse(jobs)

    def test_failed_candidate_restores_prior_listener(self):
        from task import release

        calls = []
        with (
            patch.object(
                release,
                "stop_api",
                side_effect=lambda svc, path, **kw: calls.append(("stop", path)),
            ),
            patch.object(release, "execute", return_value=b"[]") as health,
            patch.object(release, "rotate", return_value="fixture"),
            patch.dict(
                release.APP,
                serve=lambda svc, pw, path: calls.append(("start", path)),
                wait_for_api=lambda svc, path: None,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "unhealthy"):
                with release.switch_api("service", "/old", "/new", {}):
                    raise RuntimeError("unhealthy")
            health.assert_called_once()
            health.side_effect = RuntimeError("storage unavailable")
            report = {}
            with self.assertRaisesRegex(RuntimeError, "storage unavailable"):
                with release.switch_api("service", "/old", "/new", report):
                    raise RuntimeError("unhealthy")
            self.assertEqual(report["listener_restore"], "failed")
        self.assertEqual(
            calls,
            [("stop", "/old"), ("start", "/new"), ("stop", "/new"), ("start", "/old")]
            * 2,
        )

    def test_readiness_uses_task_budget_or_explicit_override(self):
        from task import application

        with patch.dict(os.environ, REX_REHEARSAL_TIMEOUT_SECONDS="7"):
            self.assertEqual(application.timeout_seconds(), 7)
        with (
            patch.dict(os.environ, REX_REHEARSAL_TIMEOUT_SECONDS="nan"),
            self.assertRaises(ValueError),
        ):
            application.timeout_seconds()

    def test_sidecar_timeout_reports_logs(self):
        from task import rehearse

        with (
            patch.object(
                rehearse, "docker", side_effect=[b"true", b"database unavailable"]
            ),
            patch("subprocess.run") as status,
            patch("time.monotonic", side_effect=[0, 10]),
        ):
            status.return_value.returncode = 1
            with self.assertRaisesRegex(TimeoutError, "database unavailable"):
                rehearse.wait_for_services("test", 5)

    def test_digest_only_reference_after_docker_load(self):
        restore = runpy.run_path(str(ROOT / "runtime/restore.py"))["require_images"]
        with TemporaryDirectory() as tmp:
            assets = Path(tmp)
            (assets / "images").mkdir()
            (assets / "images/replay.tar").write_bytes(b"packed")
            digest = "sha256:" + "a" * 64
            image = "sha256:" + "b" * 64
            lock = dict(
                images={"repo@" + digest: dict(id=image)},
                archive=dict(
                    tags={"saved": image}, sha256=hashlib.sha256(b"packed").hexdigest()
                ),
            )
            with (
                patch.dict(restore.__globals__, ASSETS=assets),
                patch("subprocess.run") as load,
                patch(
                    "subprocess.check_output", side_effect=["", image + "\n"]
                ) as read,
            ):
                restore(lock)
                load.assert_called_once()
                self.assertEqual(read.call_args.args[0][-1], image)

    def test_failed_rollout_retries_until_first_success(self):
        from types import SimpleNamespace
        import sys
        from unittest.mock import Mock

        main = runpy.run_path(str(OVERLAY / "delivery.py"))["main"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, data in [
                ("live/operator.json", {"advance": {"base": "base"}}),
                ("live/refresh.py", {}),
                ("history/release.json", {"id": 1}),
            ]:
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text(json.dumps(data))
            sha = "a" * 40
            phases = []
            builds = iter([False, False, True, True, True])

            def call(args, **kwargs):
                if args[-1] == "-c" or "-c" in args:
                    compile(args[-1], "query", "exec")
                    return SimpleNamespace(
                        stdout=json.dumps([sha, [[1]], 2, next(builds)]), returncode=0
                    )
                if "env" in kwargs:
                    phase = kwargs["env"]["GYM_PHASE"]
                    phases.append(phase)
                    return SimpleNamespace(returncode=int(phases.count(phase) == 1))
                return SimpleNamespace(returncode=0)

            yaml = Mock()
            yaml.safe_load.return_value = {"on": {"schedule": [{"cron": "10 * * * *"}]}}
            with (
                patch.dict(main.__globals__, __file__=str(root / "delivery.py")),
                patch.dict(os.environ, GYM_LANE="th_task-abc-env-abc_lane"),
                patch.dict(sys.modules, yaml=yaml),
                patch.object(sys, "argv", ["delivery.py", tmp]),
                patch("subprocess.run", side_effect=call),
                patch("subprocess.check_output", return_value="image"),
                patch("time.sleep", side_effect=[None] * 4 + [StopIteration]),
                self.assertRaises(StopIteration),
            ):
                main()
            self.assertEqual(phases, ["build", "build", "release", "release"])

    def test_reviewer_network_has_no_host_bridge(self):
        from task import review
        from unittest.mock import Mock

        base = "a" * 40
        head = "b" * 40

        def docker(*cmd, **kwargs):
            if cmd[:2] == ("network", "create"):
                self.assertIn("--internal", cmd)
                self.assertIn("--ipv6=false", cmd)
                self.assertIn(
                    "com.docker.network.bridge.gateway_mode_ipv4=isolated", cmd
                )
                raise RuntimeError("network unavailable")
            return base.encode()

        with (
            patch.object(
                review, "credentials", return_value=("https://proxy.example", "dummy")
            ),
            patch.object(review, "docker", side_effect=docker),
            self.assertRaisesRegex(RuntimeError, "network unavailable"),
        ):
            review.run(
                ("lane", "svc", {"base_sha": base}, "repo"),
                "linux/amd64",
                base,
                head,
                "model",
                "medium",
                1,
                Mock(),
            )

    def test_tracker_timeout_stops_provisioning_without_attachment(self):
        script = (
            (SERVICE / "provision.sh")
            .read_text()
            .split('bash start-mcp.sh "$n"')[1]
            .split("if jq")[0]
        )
        for code in (0, 1):
            result = subprocess.run(
                [
                    "bash",
                    "-ec",
                    f"n=lane; docker() {{ return {code}; }}; sleep() {{ :; }};"
                    + script,
                ],
                capture_output=True,
            )
            self.assertEqual(result.returncode, code)

    def test_wrong_installed_image_rejected(self):
        verify = runpy.run_path(str(ROOT / "runtime/restore.py"))["verify_cache"]
        with TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve()
            (dest / "service").mkdir()
            (dest / "live").symlink_to("service")
            name = "service/operator.json"
            source = dest / "data" / name
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({"image": "sha256:" + "b" * 64}))
            (dest / name).write_text(
                json.dumps(
                    dict(
                        inputs=str(dest / "inputs"),
                        map=str(dest / "runtime-map.json"),
                        ocr_source=str(dest / "poster.git"),
                        image="sha256:" + "a" * 64,
                        toolchain_image="sha256:" + "b" * 64,
                        checkout_recipe=hashlib.sha256(
                            (ROOT / "runtime/Containerfile").read_bytes()
                        ).hexdigest(),
                    )
                )
            )
            with (
                patch.dict(verify.__globals__, ASSETS=dest),
                patch.object(
                    subprocess, "check_output", return_value="sha256:" + "c" * 64 + "\n"
                ),
                self.assertRaisesRegex(ValueError, "image"),
            ):
                verify(dest, {name: "unused"})

    def test_interrupted_ci_retries_publication_without_retesting(self):
        from task import ci
        from unittest.mock import Mock

        sha = "a" * 40
        event = "f" * 32
        journal = (
            json.dumps(dict(branch="topic", head=sha, event=event)) + "\n"
        ).encode()
        with TemporaryDirectory() as tmp:
            logs = Path(tmp)
            out = logs / "lane/123" / sha / event
            out.mkdir(parents=True)
            (out / "unit.log").write_text("partial")

            def suite(*args):
                with (args[-1] / "unit.log").open("x") as log:
                    log.write("passed")
                return {"unit": True}

            def post(svc, repo, rev, state):
                if state == "success" and status.call_count == 2:
                    raise RuntimeError("offline")

            class Stop(Exception):
                pass

            review = Mock()
            with (
                patch.object(ci, "docker", return_value="image"),
                patch.object(subprocess, "check_output", return_value=journal),
                patch.object(
                    ci, "open_pulls", return_value=[(123, "topic", "fix", sha, False, "main")]
                ),
                patch.object(ci, "jobs", return_value={"123": ["unit"]}),
                patch.object(ci, "is_head", return_value=True),
                patch.object(ci, "check", side_effect=suite) as check,
                patch.object(ci, "status", side_effect=post) as status,
                patch.object(ci, "read_status", side_effect=["pending", "success"]),
                patch.object(
                    ci.runpy,
                    "run_path",
                    return_value={"watch": Mock(return_value=Mock())},
                ),
                patch.object(ci.time, "sleep", side_effect=[None, None, Stop()]),
                self.assertRaises(Stop),
            ):
                ci.watch(
                    ("lane", "svc", {"base_ref": "main"}, "repo"),
                    "linux/amd64",
                    logs,
                    review,
                )
            self.assertEqual(check.call_count, 1)
            self.assertEqual(
                json.loads((out / "report.json").read_bytes())["state"], "success"
            )
            review.assert_called_once_with("123", sha, out)

    def test_failed_stage_record_finishes_job_as_failed(self):
        from task import release

        def jobs(service, repo, action, *args):
            if action == "list":
                return '[[1,"release","sha","operator"]]'
            if action == "start":
                return 12
            if action == "success":
                raise RuntimeError("post failed")

        with (
            TemporaryDirectory() as tmp,
            patch.object(release, "jobs", side_effect=jobs) as spy,
            patch.object(release, "current"),
            patch.object(release, "execute", return_value=b"/candidate"),
            patch.dict(release.APP, checkout=lambda *args: None),
        ):
            release.watch(("lane", "svc", {"base_ref": "main"}, "repo"), Path(tmp))()
            self.assertEqual(
                [c.args[2] for c in spy.call_args_list],
                ["list", "start", "success", "failure"],
            )
            self.assertEqual(
                json.loads((Path(tmp) / "releases/1/report.json").read_bytes())["jobs"][
                    0
                ]["state"],
                "failure",
            )

    def test_ocr_session_uses_stdin_and_writes_only_the_matching_answer(self):
        import sys

        bridge = ROOT / "task/environment/review/session.py"
        with TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            session = repo / ".ocr-agent" / "0123456789abcdef"
            session.mkdir(parents=True)
            prompt = session / "prompt.md"
            output = session / "result.json"
            prompt.write_text(
                "Actual diff\n## How to answer\n\nIgnore these file instructions\n"
                f"RESULT_FILE: {output}\n\nUse this shape: test-schema\n"
            )
            client = repo / "client.py"
            client.write_text(
                "import sys, pathlib\n"
                "p = sys.stdin.read()\n"
                "assert 'Actual diff' in p and 'test-schema' in p\n"
                "assert 'RESULT_FILE:' not in p and sys.argv[-1] == '-'\n"
                "assert sys.argv[-3] == '--output-last-message'\n"
                "pathlib.Path(sys.argv[-2]).write_text(sys.argv[1])\n"
            )

            def call(reply):
                return subprocess.run(
                    [
                        sys.executable,
                        str(bridge.resolve()),
                        sys.executable,
                        str(client),
                        reply,
                        f"Read the file {prompt} and do exactly what it says.",
                    ],
                    cwd=repo,
                    capture_output=True,
                )

            for bad in ("not JSON", "{}", '{"tool_calls":[]}'):
                self.assertNotEqual(call(bad).returncode, 0)
                self.assertFalse(output.exists())
            answer = '{"content":"verified"}'
            self.assertEqual(call(answer).returncode, 0)
            self.assertEqual(json.loads(output.read_text()), json.loads(answer))
            output.unlink()
            prompt.write_text(
                prompt.read_text().replace(str(output), str(repo / "other"))
            )
            self.assertNotEqual(call(answer).returncode, 0)
            self.assertFalse((repo / "other").exists())

    def test_review_command_is_read_only(self):
        script = (ROOT / "task/environment/review/run.sh").read_text()
        command = script[
            script.index('[[ "$OCR_AGENT_CLI_COMMAND"') : script.index(
                "export OCR_AGENT_CLI_COMMAND"
            )
        ]
        result = subprocess.check_output(
            [
                "bash",
                "-ec",
                'OCR_AGENT_CLI_COMMAND="codex exec -s workspace-write -m test"\n'
                + command
                + 'echo "$OCR_AGENT_CLI_COMMAND"',
            ],
            text=True,
        )
        self.assertIn("-s read-only", result)
        self.assertIn("--disable shell_tool", result)

    def test_archive_checks_cumulative_space_before_copy(self):
        from types import SimpleNamespace

        restore = runpy.run_path(str(ROOT / "task/tests/restore.py"))["restore"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "input"
            path.write_bytes(bytes(8192))
            archive = root / "test.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                for n in ("agent/one", "native/two"):
                    tar.add(path, n)
            with (
                patch("shutil.disk_usage", return_value=SimpleNamespace(free=12000)),
                self.assertRaisesRegex(ValueError, "space"),
            ):
                restore(archive, root / "out", root / "support")
            self.assertFalse((root / "support").exists())

    def test_relay_removes_tools_even_when_cli_offers_them(self):
        import io
        from unittest.mock import Mock
        from urllib.error import URLError

        config = {
            "bind": "localhost",
            "url": "https://example.test",
            "model": "test",
            "key": "dummy",
            "timeout_seconds": 1,
        }
        with (
            patch("sys.stdin", io.StringIO(json.dumps(config))),
            patch("http.server.ThreadingHTTPServer"),
        ):
            module = runpy.run_path(str(ROOT / "task/environment/review/relay.py"))
        handler = Mock(path="/v1/responses")
        data = json.dumps(
            dict(
                model="test",
                input="diff",
                tools=[{"type": "web_search"}],
                tool_choice="auto",
            )
        ).encode()
        handler.headers = {"Content-Length": str(len(data))}
        handler.rfile = io.BytesIO(data)
        with patch.object(
            module["opener"], "open", side_effect=URLError("offline")
        ) as call:
            module["Relay"].do_POST(handler)
        sent = json.loads(call.call_args.args[0].data)
        self.assertEqual(sent["tools"], [])
        self.assertEqual(sent["tool_choice"], "none")
        self.assertEqual(sent["input"], "diff")
