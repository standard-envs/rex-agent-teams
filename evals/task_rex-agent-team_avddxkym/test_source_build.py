"""Exercise task-only image staging without a repository, a daemon or a login."""

from pathlib import Path
import os
import sys
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


def stub_dependency(task):
    """Test the packer on a checkout without access to private Harbor sources."""
    import hashlib
    import json

    services = task / "environment/services"
    lock = services / "api-lock.json"
    metadata = json.loads(lock.read_text())
    (services / "harbor.tar.gz").write_bytes(b"fixture")
    (services / "ocr.tar.gz").write_bytes(b"fixture")
    metadata["ocr"] = metadata["harbor"] = hashlib.sha256(b"fixture").hexdigest()
    inputs = task / "environment/operator_inputs"
    inputs.mkdir(exist_ok=True)
    (inputs / "ocr-action.yml").write_bytes(b"fixture")
    (inputs / "private").write_bytes(b"operator-only")
    metadata["ocr_action"] = hashlib.sha256(b"fixture").hexdigest()
    lock.write_text(json.dumps(metadata))


class SourceBuild(unittest.TestCase):
    def test_standalone_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task = root / "standalone"
            shutil.copytree(
                ROOT / "task",
                task,
                ignore=shutil.ignore_patterns(
                    "images",
                    "data",
                    "setup",
                    "initial_state",
                    "plugins",
                    "__pycache__",
                    "harbor.tar.gz",
                    "ocr.tar.gz",
                ),
            )
            stub_dependency(task)
            opening = task / "environment/initial_state"
            opening.mkdir()
            (opening / "shallow").touch()
            (opening / "manifest.json").write_text('{"initial_checkout": "opening"}')
            (opening / "initial-state.json").write_text(
                '{"base_sha": "opening", "open_pulls": [{"sha": "pull"}]}'
            )
            config = task / "environment/plugin/docker-sandbox-environments/etc/codex"
            config.chmod(0o700)
            (config / "config.toml").chmod(0o600)
            from task.build import lane_context
            from unittest.mock import patch

            with patch("task.build.ENV", task / "environment"):
                lane_context(root / "stage")
            staged = root / "stage/etc/codex"
            self.assertEqual(staged.stat().st_mode & 0o777, 0o755)
            self.assertEqual((staged / "config.toml").stat().st_mode & 0o777, 0o644)
            docker = root / "docker"
            docker.write_text("""#!/bin/sh
set -eu
[ "$1" != version ] || { echo linux/arm64; exit 0; }
test "$1" = build
for arg in "$@"; do context="$arg"; done
cd "$context"
test ! -e data
test ! -e images
if [ -f lane.dockerfile ]; then
    test -x bin/lane-start
    test -f carry-in.sql
    test -f plugin/scripts/team.py
    test ! -e plugin/docker-sandbox-environments
    test "$(tr '\\n' ' ' <opening/commits)" = "opening pull "
    echo lane
else
    test -f Dockerfile
    test -f start.py
    case "$*" in *"--build-arg=HISTORY_COMMIT=opening "*) echo services;; esac
fi
""")
            docker.chmod(0o755)
            result = subprocess.check_output(
                [sys.executable, str(task / "build.py")],
                cwd=root,
                env={"PATH": str(root) + os.pathsep + os.defpath},
                text=True,
            )
            self.assertIn("services", result.splitlines())
            self.assertIn("lane", result.splitlines())
            self.assertTrue((task / "team/plugins/rex-agent-team/launch/mac").is_file())


class StartingState(unittest.TestCase):
    def test_incomplete_opening_is_rejected(self):
        from task.rehearse import validate

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "opening.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "manifest.json"):
                validate(root, root)

    def test_missing_or_changed_inputs_fail_before_start(self):
        import hashlib
        import json
        from task.rehearse import validate

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "initial_state"
            state.mkdir()
            (state / "board.json").write_text("original")
            digest = hashlib.sha256(b"original").hexdigest()
            names = json.loads((ROOT / "task/environment/opening.json").read_bytes())
            for name in names.keys() - {"history.pack"}:
                (state / name).write_text("original")
            (root / "opening.json").write_text(json.dumps(dict.fromkeys(names, digest)))
            with self.assertRaisesRegex(ValueError, "history.pack"):
                validate(root, root)
            (state / "history.pack").write_text("original")
            validate(root, root)
            (state / "board.json").write_text("changed")
            with self.assertRaisesRegex(ValueError, "board.json"):
                validate(root, root)
            (state / "board.json").unlink()
            (state / "board.json").symlink_to("history.pack")
            with self.assertRaisesRegex(ValueError, "board.json"):
                validate(root, root)


class TrackerRoster(unittest.TestCase):
    def test_selected_members_only(self):
        from task.rehearse import members

        with tempfile.TemporaryDirectory() as tmp:
            task = Path(tmp)
            (task / "task.toml").write_text(
                '[[metadata.team.members]]\nname="orchestrator"\n'
                '[[metadata.team.members]]\nname="agent12"\n'
            )
            self.assertEqual(members(task), ["orchestrator", "agent12"])


class PortableArchive(unittest.TestCase):
    def test_only_declared_seed_is_included(self):
        import tarfile
        from task.export_opening import pack

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task = root / "task"
            shutil.copytree(
                ROOT / "task",
                task,
                ignore=shutil.ignore_patterns(
                    "images",
                    "data",
                    "setup",
                    "initial_state",
                    "plugins",
                    "__pycache__",
                    "harbor.tar.gz",
                    "ocr.tar.gz",
                ),
            )
            stub_dependency(task)
            seed = task / "environment/initial_state"
            seed.mkdir()
            (seed / "board.json").write_text("[]")
            (seed / "credentials").write_text("private")
            import json
            import hashlib

            opening = task / "environment/opening.json"
            names = json.loads(opening.read_bytes())
            for name in names:
                (seed / name).write_text("[]")
            opening.write_text(
                json.dumps(dict.fromkeys(names, hashlib.sha256(b"[]").hexdigest()))
            )
            (task / "environment/images").mkdir()
            (task / "environment/images/replay.tar").touch()
            (task / "environment/services/.env").touch()
            target = root / "trial.tar"
            pack(task, target)
            with tarfile.open(target) as archive:
                self.assertIn(
                    "task/environment/initial_state/board.json", archive.getnames()
                )
                self.assertIn("task/build.py", archive.getnames())
                self.assertIn("task/application.py", archive.getnames())
                for relative in (
                    "ci.py",
                    "environment/ci.json",
                    "environment/ci-check.sh",
                    "environment/ci-db.sh",
                ):
                    self.assertIn("task/" + relative, archive.getnames())
                self.assertIn("task/environment/api_probe.py", archive.getnames())
                for path in (
                    "review.py",
                    "release.py",
                    "coordination.py",
                    "replay_checks.sh",
                    "environment/release_jobs.py",
                    "environment/services/release_gate.py",
                    "environment/services/release.json",
                    "environment/operator_inputs/ocr-action.yml",
                    "environment/review/run.sh",
                    "environment/review/session.py",
                    "environment/review/forge.py",
                    "environment/review/relay.py",
                    "environment/services/post.mjs",
                    "environment/services/ocr.tar.gz",
                ):
                    self.assertIn("task/" + path, archive.getnames())
                self.assertIn(
                    "task/environment/services/harbor.tar.gz", archive.getnames()
                )
                self.assertIn(
                    "task/environment/services/Dockerfile", archive.getnames()
                )
                self.assertNotIn(
                    "task/environment/initial_state/credentials", archive.getnames()
                )
                self.assertNotIn("task/environment/services/.env", archive.getnames())
                self.assertNotIn(
                    "task/environment/images/replay.tar", archive.getnames()
                )
                self.assertNotIn(
                    "task/environment/operator_inputs/private", archive.getnames()
                )
            with self.assertRaises(FileExistsError):
                pack(task, target)
            (task / "environment/operator_inputs/ocr-action.yml").write_bytes(
                b"changed"
            )
            with self.assertRaisesRegex(ValueError, "action metadata"):
                pack(task, root / "other.tar")


class MigratedApplication(unittest.TestCase):
    def test_migration_report_must_match_actual_database_and_checkout(self):
        from task.application import verify_schema

        verify_schema("abcd", "abcd", "3 migrations, head abcd, 0 pending")
        for current, report in [
            ("abcd", "3 migrations, head abcd, 1 pending"),
            ("abcd", "3 migrations, head wrong, 0 pending"),
            ("other", "3 migrations, head abcd, 0 pending"),
            ("abcd\nother", "3 migrations, head abcd, 0 pending"),
            ("abcd", ""),
        ]:
            with (
                self.subTest(report=report, current=current),
                self.assertRaises(ValueError),
            ):
                verify_schema("abcd", current, report)

    def test_dependencies_must_be_inside_service_context(self):
        from task.build import verify_dependencies

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            actual = root / "environment/services"
            actual.mkdir(parents=True)
            for name in ("api-lock.json", "api.txt"):
                shutil.copyfile(ROOT / "task/environment/services" / name, actual / name)
            stub_dependency(root)
            verify_dependencies(actual)
            linked = root / "linked"
            linked.symlink_to(actual, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "linked"):
                verify_dependencies(linked)
            lock = actual / "api-lock.json"
            lock.rename(root / "outside.json")
            lock.symlink_to(root / "outside.json")
            with self.assertRaisesRegex(ValueError, "linked"):
                verify_dependencies(actual)

    def test_unverified_dependencies_rejected(self):
        import json
        from task.build import verify_dependencies

        with tempfile.TemporaryDirectory() as tmp:
            services = Path(tmp)
            (services / "api-lock.json").write_text(
                json.dumps({"harbor": "wrong", "requirements": "wrong"})
            )
            (services / "harbor.tar.gz").write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "harbor.tar.gz"):
                verify_dependencies(services)


class ConcurrentStartup(unittest.TestCase):
    def test_failed_peer_also_releases_ready_lane(self):
        from contextlib import contextmanager
        from threading import Barrier
        from unittest.mock import patch
        from task import rehearse

        both_started = Barrier(2)
        cleaned = []

        @contextmanager
        def start(prefix, platform):
            worker = both_started.wait(timeout=5)
            try:
                if worker == 0:
                    raise RuntimeError("migration failed")
                yield worker
            finally:
                cleaned.append(worker)

        with (
            patch.object(rehearse, "opened", start),
            self.assertRaisesRegex(RuntimeError, "migration failed"),
        ):
            with rehearse.trials("test", "linux/amd64", 2):
                self.fail("No trial should proceed")
        self.assertCountEqual(cleaned, [0, 1])


class PushTests(unittest.TestCase):
    def test_only_latest_complete_push_per_watched_branch_runs(self):
        import json
        from task.ci import pending

        def push(branch, digit):
            return (
                json.dumps({"branch": branch, "head": digit * 40, "event": digit * 32})
                + "\n"
            ).encode()

        events = push("feature", "a") + push("unrelated", "b") + push("feature", "c")
        self.assertEqual(
            [row["head"] for row in pending(events + b'{"branch":', {"feature"})],
            ["c" * 40],
        )
        self.assertEqual(pending(events + push("feature", "0"), {"feature"}), [])
        with self.assertRaises(ValueError):
            pending(push("feature", "."), {"feature"})

    def test_followup_never_requires_an_unmerged_sibling_test_or_ignores_a_deletion(
        self,
    ):
        from task import ci
        from unittest.mock import patch

        state = dict(base_ref="trunk", open_pulls=[dict(number=2, sha="a" * 40)])
        world = ("lane", "service", state, "repo")
        paths = {"api": ["base.py", "new.py", "sibling.py", "missing.py"]}
        trees = {
            "refs/heads/trunk": "base.py",
            "b" * 40: "new.py",
            "a" * 40: "sibling.py",
        }
        with patch.object(
            ci,
            "docker",
            side_effect=lambda *cmd: trees[cmd[cmd.index("--name-only") + 1]],
        ):
            result = ci.followup_tests(world, "b" * 40, paths, ())
        self.assertEqual(result["api"], ["base.py", "new.py", "missing.py"])
        self.assertEqual(len(paths["api"]), 4)

    def test_stacked_pull_keeps_the_tests_its_parent_added(self):
        from task import ci
        from unittest.mock import patch

        world = ("lane", "service", dict(base_ref="trunk", open_pulls=[]), "repo")
        parent = "a" * 40
        trees = {"refs/heads/trunk": "main.py", "refs/heads/parent": "parent.py", "b" * 40: "", parent: "parent.py\nmain.py"}
        paths = {"api": ["main.py", "parent.py", "gone.py"]}
        with patch.object(ci, "docker", side_effect=lambda *cmd: trees[cmd[cmd.index("--name-only") + 1]]):
            stacked = ci.followup_tests(world, "b" * 40, paths, (parent,), base_ref="parent")
            alone = ci.followup_tests(world, "b" * 40, paths, (parent,))
        # Its parent dropped main.py. The stacked pull request still has to run it.
        self.assertEqual(stacked["api"], ["main.py", "parent.py", "gone.py"])
        self.assertEqual(alone["api"], ["main.py", "gone.py"])

    def test_followup_includes_live_siblings_when_starting_empty(self):
        from task import ci
        from unittest.mock import patch

        world = ("lane", "service", dict(base_ref="trunk", open_pulls=[]), "repo")
        sibling = "c" * 40
        with (
            patch.object(
                ci, "open_pulls", return_value=[[5, "late", "title", sibling, False, "parent"]]
            ),
            patch.object(
                ci,
                "docker",
                side_effect=lambda *cmd: "late.py" if sibling in cmd else "",
            ),
        ):
            with patch.object(
                ci, "pending", return_value=[dict(branch="late", head=sibling)]
            ):
                *_, live_heads, base_ref = next(ci.dispatches(b"journal", world, {}, {}))
            self.assertEqual(base_ref, "parent")
            tests = ci.followup_tests(
                world, "b" * 40, {"api": ["late.py", "unknown.py"]}, live_heads
            )
        self.assertEqual(tests, {"api": ["unknown.py"]})

    def test_yaml_is_decoded_in_the_service_with_the_original_bytes(self):
        from task import review
        from unittest.mock import patch

        with patch.object(review, "docker", return_value=b'{"on":"true"}') as run:
            self.assertEqual(review.read_yaml("forge", b"on: true"), {"on": "true"})
        self.assertEqual(run.call_args.args[:3], ("exec", "-i", "forge"))
        self.assertEqual(run.call_args.kwargs["data"], b"on: true")

    def test_suite_selection_does_not_require_startup_prs(self):
        from task.ci import jobs

        plan = {"pulls": {"8": ["unit"]}, "tests": {"unit": ["test_work.py"]}}
        self.assertEqual(jobs(plan), {"8": ["unit"]})
        self.assertEqual(jobs({"tests": plan["tests"], "default_suites": ["unit"]}), {})
        for bad in ([], ["unknown"], ["unit", "unit"], [".."]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                jobs(dict(plan, pulls={"8": bad}))

    def test_stale_head_cannot_receive_success_and_results_are_scoped(self):
        from task import ci
        import json
        from unittest.mock import patch

        plan = json.loads((ci.ENV / "ci.json").read_bytes())
        number = next(iter(plan["pulls"]))
        world = (
            "worker",
            "forge",
            {
                "base_ref": "main",
                "open_pulls": [
                    {"number": int(pr), "head": "topic" + pr} for pr in plan["pulls"]
                ],
            },
            "repo",
        )
        update = {"head": "a" * 40, "branch": "topic" + number, "event": "d" * 32}
        journal = json.dumps(update).encode() + b"\n"
        for current, passed, expected in [
            (False, True, "error"),
            (True, False, "failure"),
            (True, True, "success"),
        ]:
            with (
                self.subTest(expected=expected),
                tempfile.TemporaryDirectory() as tmp,
                patch.object(ci, "docker", return_value="local-image"),
                patch.object(ci.subprocess, "check_output", return_value=journal),
                patch.object(
                    ci,
                    "open_pulls",
                    return_value=[
                        (int(number), "topic" + number, "fix", "a" * 40, False, "main")
                    ],
                ),
                patch.object(ci, "is_head", side_effect=[True, current]),
                patch.object(ci, "check", return_value={"check": passed}),
                patch.object(ci, "status") as status,
                patch.object(ci, "read_status", return_value=expected),
                patch.object(ci.time, "sleep", side_effect=KeyboardInterrupt),
                patch("builtins.print"),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    ci.watch(world, "linux/amd64", Path(tmp))
                self.assertEqual(
                    [call.args[2:] for call in status.call_args_list],
                    [("a" * 40, "pending"), ("a" * 40, expected)],
                )
                report = (
                    Path(tmp)
                    / "worker"
                    / number
                    / ("a" * 40)
                    / ("d" * 32)
                    / "report.json"
                )
                self.assertEqual(json.loads(report.read_bytes())["state"], expected)


class ToolExitCodes(unittest.TestCase):
    def test_alembic_uses_255_for_a_rejected_upgrade(self):
        from task.ci import suite_passed

        self.assertFalse(suite_passed("migrate", 255))
        self.assertTrue(suite_passed("migrate", 0))
        self.assertFalse(suite_passed("core", 1))
        for suite, code in [("core", 255), ("core", 5), ("migrate", 127)]:
            with self.subTest(suite=suite, code=code), self.assertRaises(RuntimeError):
                suite_passed(suite, code)


class ReviewTests(unittest.TestCase):
    def test_only_captured_forge_approval_policy_is_applied(self):
        from task import review
        from unittest.mock import patch

        world = ("lane", "sidecar", {"base_ref": "trunk"}, "repo")
        with patch.object(review, "forge") as forge:
            for count in (0, 2):
                review.setup_forge(world, {"required_approving_review_count": count})
                forge.assert_called_with(
                    "sidecar", "repo", "setup", "trunk", str(count)
                )
            for invalid in (
                {},
                {"required_approving_review_count": -1},
                {"required_approving_review_count": False},
            ):
                with self.assertRaises(ValueError):
                    review.setup_forge(world, invalid)

    def test_review_policy_follows_the_selected_job_and_action_defaults(self):
        from task import review
        from unittest.mock import patch

        defaults = {
            "llm_timeout": {"default": "300"},
            "review_task_timeout": {"default": "23"},
            "llm_protocol": {},
            "llm_model": {},
            "github_token": {},
            "stream_progress": {"default": "false"},
            "review_concurrency": {},
        }
        inputs = {
            "llm_protocol": "agent-cli",
            "llm_timeout": "27",
            "llm_model": "${{ steps.card.outputs.model }}",
            "github_token": "${{ github.token }}",
            "review_concurrency": "2",
        }
        step = {"uses": "example/check@abc", "with": inputs}
        job = {"timeout-minutes": "44", "steps": [{"uses": "other/action@abc"}, step]}
        with patch.dict(os.environ, REX_REHEARSAL_TIMEOUT_SECONDS="0.75"):
            result = review.resolve_options(job, defaults, step["uses"])
        self.assertEqual(result["llm_timeout"], "27")
        self.assertEqual(result["review_task_timeout"], "23")
        self.assertEqual(result["review_concurrency"], "2")
        self.assertNotIn("github_token", result)
        self.assertNotIn("llm_model", result)
        del inputs["llm_timeout"]
        inputs["review_task_timeout"] = "8"
        inherited = review.resolve_options(job, defaults, step["uses"])
        self.assertEqual(inherited["llm_timeout"], "300")
        self.assertEqual(inherited["review_task_timeout"], "8")
        self.assertEqual(
            review.resolve_options(job, defaults, step["uses"], 19)["llm_timeout"], "19"
        )
        with self.assertRaises(ValueError):
            review.resolve_options(job, defaults, "example/check@other")
        for bad in ("0", "121", "1.5", "${{ vars.VALUE }}", "yes"):
            inputs["review_task_timeout"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                review.resolve_options(job, defaults, step["uses"])

    def test_automation_checks_job_ids_and_keeps_values_private(self):
        import json
        from task import review

        doc = {
            "name": "Ship",
            "on": {"release": {}},
            "env": {"REGISTRY": "private-value"},
            "jobs": {
                "apply": {
                    "steps": [
                        {
                            "with": {"key": "private-value"},
                            "env": {"KEY": "private-value"},
                        }
                    ]
                }
            },
        }
        stage = {"name": "Ship", "path": "ship.yml", "job": "apply"}
        data = review.automation(doc, stage)
        self.assertEqual(data["jobs"]["apply"]["parameters"], ["key"])
        self.assertEqual(
            data["jobs"]["apply"]["environment_names"], ["KEY", "REGISTRY"]
        )
        self.assertNotIn("private-value", json.dumps(data))
        for change in ({"job": "missing"}, {"name": "Different"}):
            with self.assertRaises(ValueError):
                review.automation(doc, dict(stage, **change))

    def test_review_inventory_accounts_for_every_input_without_secret_values(self):
        import json
        from task import review

        action = {
            "inputs": {
                "llm_timeout": {},
                "llm_model": {},
                "github_token": {},
                "new_option": {"default": "private-value"},
            },
            "runs": {
                "steps": [
                    {
                        "env": {
                            "OCR_LLM_TOKEN": "private-value",
                            "OCR_LLM_TIMEOUT": "${{ inputs.llm_timeout }}",
                        }
                    }
                ]
            },
        }
        job = {
            "env": {"OPERATOR": "private-value"},
            "steps": [
                {
                    "uses": "org/ocr@ref",
                    "with": {"github_token": "private-value", "llm_timeout": "8"},
                },
                {"env": {"KEY": "private-value"}},
            ],
        }
        report = review.inventory(job, action, "org/ocr@ref", {"llm_timeout": "8"})
        self.assertEqual(set(report["inputs"]), set(action["inputs"]))
        self.assertEqual(report["inputs"]["new_option"]["handling"], "unmapped")
        self.assertEqual(report["inputs"]["llm_timeout"]["source"], "workflow")
        self.assertEqual(
            report["environment_names"],
            ["KEY", "OCR_LLM_TIMEOUT", "OCR_LLM_TOKEN", "OPERATOR"],
        )
        self.assertEqual(report["bindings"]["OCR_LLM_TIMEOUT"], ["inputs.llm_timeout"])
        self.assertNotIn("private-value", json.dumps(report))

    def test_preflight_checks_the_real_review_flags_without_model_access(self):
        from task import review
        from unittest.mock import patch

        with patch.object(review, "docker") as docker:
            review.check_options(
                "service",
                {
                    "llm_timeout": "1200",
                    "review_task_timeout": "15",
                    "stream_progress": "true",
                },
            )
        args = docker.call_args.args
        self.assertIn("OCR_LLM_TIMEOUT=1200", args)
        self.assertIn("REVIEW_TASK_TIMEOUT=15", args)
        self.assertIn("--check-options", args)
        script = docker.call_args.kwargs["data"]
        self.assertEqual(script, (review.HERE / "run.sh").read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "ocr"
            binary.write_text('#!/bin/sh\necho "$@"\n')
            binary.chmod(0o700)
            result = subprocess.check_output(
                ["bash", "-s", "--", "--check-options"],
                input=script,
                env={
                    "PATH": tmp + os.pathsep + os.environ["PATH"],
                    "REVIEW_TASK_TIMEOUT": "15",
                    "OCR_LLM_TIMEOUT": "1200",
                    "STREAM_PROGRESS": "true",
                },
            )
            self.assertIn(b"--timeout 15", result)
            self.assertIn(b"--help", result)

    def test_review_needs_explicit_credentials(self):
        from task.review import credentials
        from unittest.mock import patch

        for url in ("", "http://host", "https://user@host", "https://host?key"):
            with (
                self.subTest(url=url),
                patch.dict(
                    os.environ,
                    dict(LANE_PROXY=url, LANE_PROXY_KEY="example"),
                    clear=True,
                ),
            ):
                with self.assertRaises(ValueError):
                    credentials()
        with patch.dict(os.environ, {"LANE_PROXY": "https://host"}, clear=True):
            with self.assertRaises(ValueError):
                credentials()

    def test_coverage_requires_the_selected_revision_and_successful_requests(self):
        from task.review import valid

        selected = [{"path": "changed.py"}]
        manifest = dict(
            input={"resolved_base": "old", "resolved_head": "new"},
            coverage=dict(selected=selected, completed=selected, failed=[]),
        )
        result = dict(status="complete", manifest=manifest)
        valid(result, "old", "new", {"changed.py", "filtered.py"}, ["200"])
        for base, head, paths, codes in [
            ("moved", "new", {"changed.py"}, ["200"]),
            ("old", "moved", {"changed.py"}, ["200"]),
            ("old", "new", {"other.py"}, ["200"]),
            ("old", "new", {"changed.py"}, []),
            ("old", "new", {"changed.py"}, ["200", "429"]),
        ]:
            with (
                self.subTest(base=base, head=head, paths=paths, codes=codes),
                self.assertRaises(ValueError),
            ):
                valid(result, base, head, paths, codes)
        for update in (
            {"completed": []},
            {"failed": selected},
            {"selected": [], "completed": []},
        ):
            bad = dict(manifest, coverage={**manifest["coverage"], **update})
            with self.assertRaises(ValueError):
                valid(dict(result, manifest=bad), "old", "new", {"changed.py"}, ["200"])

    def test_superseded_or_failed_review_cannot_pass(self):
        import json
        from task import review
        from unittest.mock import patch

        world = ("lane", "sidecar", {"base_ref": "main"}, "repo")
        for failure in ("run", "current", None):
            calls = []

            def forge(service, repo, action, *args):
                calls.append((action, *args))
                if action == failure:
                    raise ValueError("superseded")
                return "17 old"

            with (
                self.subTest(failure=failure),
                tempfile.TemporaryDirectory() as temp,
                patch.object(review, "credentials"),
                patch.object(
                    review,
                    "source_options",
                    return_value={
                        "llm_timeout": "32",
                        "review_task_timeout": "10",
                        "stream_progress": "true",
                    },
                ),
                patch.object(review, "forge", forge),
                patch.object(review, "docker"),
                patch.object(
                    review, "run", side_effect=ValueError if failure == "run" else None
                ),
                patch.object(review, "publish", return_value={"head": "new"}) as post,
            ):
                process = review.reviewer(world, "linux/amd64", "model", "medium", 1200)
                verdict = process("31", "new", Path(temp))
                report = json.loads((Path(temp) / "review-report.json").read_bytes())
                self.assertEqual(verdict, "error" if failure else "success")
                self.assertEqual(report["state"], verdict)
                self.assertEqual(
                    calls[-1],
                    ("finish", "17", "new", "failure" if failure else "success"),
                )
                self.assertEqual(post.called, failure != "run")

    def test_branch_catalog_must_be_ready_before_the_first_push(self):
        from task.rehearse import verify_branches

        state = {
            "base_ref": "trunk",
            "base_sha": "a",
            "open_pulls": [{"head": "topic", "sha": "b"}],
        }
        base = {"name": "trunk", "commit": {"sha": "a"}}
        candidate = {"name": "topic", "commit": {"sha": "b"}}
        verify_branches(state, [candidate, base])
        for rows in (
            [],
            [base],
            [base, base, candidate],
            [base, dict(candidate, commit={"sha": "a"})],
        ):
            with self.assertRaisesRegex(ValueError, "branch catalog"):
                verify_branches(state, rows)


class ReleaseTests(unittest.TestCase):
    def test_gate_requires_the_successful_job_and_exact_applied_revision(self):
        from task.environment.services.release_gate import applied

        self.assertTrue(applied("ok", "2026-01-01T12:00:00Z 19 applied ok gateway.py"))
        for bad in (
            "",
            "19 applied ok2 gateway.py",
            "19 pending ok gateway.py",
            "19 applied ok gateway.py",
            "2026-01-01T12:00:00Z 19 pending ok gateway.py",
        ):
            self.assertFalse(applied("ok", bad))

    def test_release_must_identify_one_merged_and_current_revision(self):
        from task.release import verify_target

        sha = "a" * 40
        verify_target(sha, sha, sha, [sha])
        for target, tag, main, merged in (
            ("main", sha, sha, [sha]),
            (sha, "b" * 40, sha, [sha]),
            (sha, sha, "c" * 40, [sha]),
            (sha, sha, sha, []),
        ):
            with self.assertRaises(ValueError):
                verify_target(target, tag, main, merged)

    def test_missing_mismatched_or_failed_release_evidence_blocks_landing(self):
        import sqlite3
        from task.environment.services.release_gate import confirmed

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prior = {
                "run": {"id": 9, "head_sha": "a", "path": "m.yml"},
                "job": {"id": 12, "name": "migrate"},
                "excerpts": ["2026-01-01T12:00:00Z 19 applied ok gateway.py"],
            }
            db = sqlite3.connect(root / "github_emulator.db")
            self.addCleanup(db.close)
            db.executescript("""
            CREATE TABLE workflows(id,repo_id,path);
            CREATE TABLE workflow_runs(id,repo_id,workflow_id,head_sha,status,conclusion);
            CREATE TABLE workflow_jobs(id,run_id,name,status,conclusion);
            INSERT INTO workflows VALUES (1,2,'m.yml');
            INSERT INTO workflow_runs VALUES (9,2,1,'a','completed','success');
            INSERT INTO workflow_jobs VALUES (12,9,'migrate','completed','success');
            """)
            log = root / "logs/jobs/12.log"
            log.parent.mkdir(parents=True)
            self.assertFalse(confirmed(root, 2, prior, "ok"))
            log.write_text(prior["excerpts"][0] + "\n")
            self.assertTrue(confirmed(root, 2, prior, "ok"))
            self.assertFalse(confirmed(root, 3, prior, "ok"))
            self.assertFalse(confirmed(root, 2, prior, "different"))
            log.write_text(prior["excerpts"][0] + "\nextra\n")
            self.assertFalse(confirmed(root, 2, prior, "ok"))
            log.write_text(prior["excerpts"][0] + "\n")
            with db:
                db.execute("UPDATE workflow_jobs SET conclusion='failure'")
            self.assertFalse(confirmed(root, 2, prior, "ok"))

    def test_failed_export_never_publishes_partial_database_or_bundle(self):
        from task.release import snapshot
        from unittest.mock import patch
        import subprocess

        def truncated(command, stdout, check):
            stdout.write(b"truncated")
            if "pg_dump" in command:
                raise subprocess.CalledProcessError(1, command)

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("task.release.subprocess.run", side_effect=truncated),
        ):
            out = Path(tmp)
            with self.assertRaises(subprocess.CalledProcessError):
                snapshot("service", "repo", "main", "a" * 40, "b" * 40, out)
            self.assertFalse((out / "snapshot").exists())
            self.assertEqual(list(out.iterdir()), [])
