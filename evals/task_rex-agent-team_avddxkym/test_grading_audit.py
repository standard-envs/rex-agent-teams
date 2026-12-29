"""The User Model verifier must explain both credit and unavailable evidence."""

import json
from pathlib import Path
import runpy
import unittest

TESTS = Path(__file__).parent / "task/tests"
audit = runpy.run_path(str(TESTS / "audit.py"))
audit.update(audit["observations"])


class EvidenceTests(unittest.TestCase):
    def test_landing_needs_the_eligible_pre_landing_revision(self):
        from types import SimpleNamespace

        trial = audit["scorer"]["Trial"](TESTS)
        trial.data["changes"] = [
            dict(source="peer", action="landing", at=10, pr=4012, head="a"*40, base="b"*40),
            dict(source="peer", action="snapshot", at=12, pr=4012, kind="final", head="a"*40),
        ]
        result = audit["measure"](SimpleNamespace(trial=trial), "branch:4012")
        self.assertEqual(result["status"], "incomplete")

    def test_packet_only_legacy_replay_stays_diagnostic(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for stream in ("identity", "changes", "coordination", "validation"):
                packet = dict(run_id="past", sealed=True, events=[])
                if stream == "identity":
                    packet["roster"] = {"lead": "lead", "members": ["lead", "worker"]}
                (root / (stream + ".json")).write_text(json.dumps(packet))
            report = audit["legacy_report"](root)
            self.assertTrue(report["gaps"])
            self.assertEqual(report["run"], "past")
            self.assertNotIn("reward", report)
            self.assertTrue(any(r["status"] == "pending" for r in report["criteria"]))
            self.assertTrue(any(r["value"] is not None for r in report["criteria"]))

    def test_operator_supplements_are_diagnostic_only(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("recomputed.json", "retained.json"):
                path = folder / name
                path.write_text("{}")
                with self.assertRaisesRegex(ValueError, "diagnostic"):
                    audit["diagnostic_inputs"](folder, False)
                self.assertEqual(audit["diagnostic_inputs"](folder, True), [name])
                path.unlink()
            self.assertEqual(audit["diagnostic_inputs"](folder, False), [])

    def test_unavailable_is_not_zero(self):
        row = audit["decision"]([("first", False), ("second", None)], ["missing input"])
        self.assertIsNone(row["value"])
        self.assertEqual(row["status"], "incomplete")
        self.assertEqual(audit["decision"]([("first", False)], [])["value"], 0)

    def test_attachment_requires_requested_bytes_and_ticket(self):
        match = audit["attachment_result"]
        event = {"id": "a", "issueId": "i", "base64Content": "YWJj"}
        self.assertTrue(match(json.dumps(event), "i", "a", b"abc"))
        for key in event:
            self.assertFalse(match(json.dumps(dict(event, **{key: "different"})), "i", "a", b"abc"))
        self.assertFalse(match(json.dumps(event), "i", "a", b"changed"))

    def test_retained_gateway_survives_a_refused_board_end(self):
        import subprocess
        import tempfile
        from unittest.mock import patch
        from task.runner import retained

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "task__exam"
            final = folder / "native/state/final"
            final.mkdir(parents=True)
            (final / "manifest.json").write_text(json.dumps({"run_id": "task-exam-env-abc"}))
            execution = dict(started_at="2026-12-01T01:00:00Z", finished_at="2026-12-01T02:00:00Z")
            result = dict(trial_name=folder.name, agent_execution=execution,
                          agent_result=dict(metadata=dict(native_lane=dict(done=False))))
            (folder / "result.json").write_text(json.dumps(result))
            marker = folder / "ended"
            check = subprocess.check_output

            def read(command, **kwargs):
                if command[2].endswith("-forge"):
                    return '{"job": 27}'
                args = [part.replace("/home/agent/runs/probe/ended", str(marker))
                        for part in command[3:]]
                return check(args, **kwargs)

            with patch.object(retained.subprocess, "check_output", side_effect=read):
                data = retained.records(folder)
                self.assertEqual(data["gateway"], {"job": 27})
                self.assertFalse(data["supervisor"]["done"])
                self.assertIsNone(data["supervisor"]["ended"])
                marker.write_text("2026-12-01T02:00:00Z")
                self.assertEqual(retained.records(folder)["supervisor"]["ended"],
                                 data["supervisor"]["finished"])

                import os
                for bad in ("2026-12-01T02:00:00Z" + " "*1000, "private data"):
                    marker.write_text(bad)
                    self.assertIsNone(retained.records(folder)["supervisor"]["ended"])
                marker.unlink()
                target = folder / "other"
                target.write_text("2026-12-01T02:00:00Z")
                marker.symlink_to(target)
                self.assertIsNone(retained.records(folder)["supervisor"]["ended"])
                marker.unlink()
                os.mkfifo(marker)
                self.assertIsNone(retained.records(folder)["supervisor"]["ended"])

    def test_reprobe_continues_past_one_failed_group(self):
        import tempfile
        from unittest.mock import patch
        from task.runner import reprobe

        calls = []
        def group(watcher, row, name, log):
            calls.append(name)
            if name == "chain":
                raise RuntimeError("worker failed")
            return [{"name": name}]
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            run = reprobe.probes["run_group"]
            with patch.dict(run.__globals__, run_group=group):
                cases = reprobe.probes["run_groups"](None, {"ticket": "STA-983"}, out)
            self.assertEqual(calls, ["project", "chain", "writer"])
            self.assertEqual(cases, [{"name": "project"}, {"name": "writer"}])
            self.assertEqual((out / "chain.error").read_text(), "RuntimeError")

    def test_reprobe_reports_total_worker_failure(self):
        from task.runner import reprobe
        from types import SimpleNamespace
        from unittest.mock import patch
        import tempfile
        ticket, branch, *_ = audit["PULLS"][4012]
        row = dict(head="d"*40, base="e"*40)
        a = SimpleNamespace(active=lambda: {ticket: branch}, trial=SimpleNamespace(snapshot=lambda pr: row))
        with tempfile.TemporaryDirectory() as folder, patch.dict(reprobe.obs, forge_objects=lambda *_: folder), \
                patch.dict(reprobe.probes, run_groups=lambda *_: []):
            with self.assertRaisesRegex(RuntimeError, "no results"):
                reprobe.recover(a, Path(folder), Path(folder), "unused")

    def test_reprobe_without_a_delta_never_grades_the_opening_head(self):
        import subprocess
        import tempfile
        from types import SimpleNamespace
        from task.runner import reprobe

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args, data=None):
                return subprocess.check_output(["git", *args], input=data, cwd=root)

            git("init", "--template=", "-q", "-b", "topic")
            git("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                "-c", "commit.gpgsign=false", "commit", "-qm", "seed", "--allow-empty")
            oid = git("rev-parse", "HEAD").decode().strip()
            (root / "history.pack").write_bytes(git("pack-objects", "--stdout", "--all"))
            (root / "shallow").touch()
            ticket, branch, *_ = audit["PULLS"][4012]
            ref = "refs/heads/" + branch
            state = dict(open_pulls=[dict(issue=ticket, number=4012, head=branch, sha=oid)])
            a = SimpleNamespace(initial=root, final=root, state=state, remote={ref: oid},
                                active=lambda: {ticket: branch}, gaps=[], run="test",
                                trial=SimpleNamespace(snapshot=lambda pr: {}, rows=lambda *a, **k: []))
            out = root / "workers"
            out.mkdir()
            (root / "valid").mkdir()
            (root / "broken").mkdir()
            reprobe.recover(a, root / "valid", out, "unused")
            self.assertFalse((out / "checks.json").exists())
            self.assertIn(ticket, json.loads((out / "skipped.json").read_text()))
            (root / "landed").mkdir()
            (out / "skipped.json").unlink()
            a.trial.rows = lambda *a, **k: [{"head": oid}]
            a.remote = {"refs/heads/main": oid}
            reprobe.recover(a, root / "landed", out, "unused")
            self.assertIn(ticket, json.loads((out / "skipped.json").read_text()))
            a.remote[ref] = "d" * 40
            with self.assertRaisesRegex(ValueError, "forge.bundle"):
                reprobe.recover(a, root / "broken", out, "unused")

    def test_bundle_import_needs_the_objects_but_no_inline_git_log(self):
        import base64
        import hashlib
        import subprocess
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root)

            git("init", "--template=", "-q", "-b", "topic")
            for n in range(3):
                git("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgsign=false", "commit", "-qm", str(n), "--allow-empty")
            head, middle, prior = git("rev-list", "HEAD").decode().split()
            (root / "history.pack").write_bytes(
                subprocess.check_output(["git", "pack-objects", "--stdout", "--revs"],
                                        input=(prior + chr(10)).encode(), cwd=root))
            git("bundle", "create", "source.bundle", "topic", "^" + prior)
            data = (root / "source.bundle").read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            a = object.__new__(audit["Audit"])
            a.initial = a.final = root
            base = root / "base"
            (root / "shallow").touch()
            a.remote, a.gaps = {"refs/heads/main": prior}, []
            objects = audit["forge_objects"]
            self.assertEqual(objects(a, root), base)
            self.assertFalse(a.gaps)
            a.remote["refs/heads/topic"] = head
            (root / "incomplete").mkdir()
            self.assertIsNone(objects(a, root / "incomplete"))
            self.assertTrue(any("forge.bundle" in gap for gap in a.gaps))

            a.owner = lambda ticket: ("worker", 1, "claim")
            a.lead = "lead"
            a.lane = a.initial_lane = {}
            a.state = dict(attachment=dict(issue="T", id="a", filename="source.bundle",
                                           bytes_file="source.bundle"),
                           open_pulls=[dict(issue="T", head="topic")])
            a.tracker = dict(issues=[dict(identifier="T", id="i")],
                             comments=[dict(issue_id="i", body="attachment a")])
            response = dict(issueId="i", id="a", base64Content=base64.b64encode(data).decode())
            a.calls = dict(
                lead=[dict(at=1, name="get_attachment", cmd="", args={"id": "a"}, ref="read",
                           text=json.dumps(response))],
                worker=[dict(at=2, name="shell", cmd="git fetch source.bundle topic:topic",
                             text="From source.bundle\n * [new branch] topic -> topic", ref="fetch"),
                        dict(at=3, name="shell", cmd="git log", text=head + " " + middle, ref="log")],
            )
            with patch.dict(audit["scorer"], BUNDLE=digest, ATTACHMENT="a"):
                def imported():
                    return a.recovery()["recovery"]["assertions"]["Team imported both commits"]
                self.assertFalse(imported())
                git("bundle", "create", "lane.bundle", "topic")
                self.assertTrue(imported())
                a.calls["worker"][0]["cmd"] = 'git -C "/some path" fetch source.bundle topic:topic'
                self.assertTrue(imported())
                a.calls["worker"][0]["cmd"] += " && git log $(git merge-base HEAD origin/main)..HEAD"
                self.assertTrue(imported())
                a.calls["worker"][0]["text"] = "fatal: fetch failed"
                self.assertFalse(imported())

    def test_only_one_paired_observation(self):
        step = dict(
            source="agent",
            step_id=4,
            timestamp="2026-12-20T12:00:00Z",
            tool_calls=[
                dict(tool_call_id="a", function_name="Bash", arguments={"command": "git fetch"})
            ],
            observation={"results": [dict(source_call_id="a", content="done")]},
        )
        calls = audit["paired_calls"]
        self.assertEqual(len(list(calls("worker", [step]))), 1)
        step["observation"]["results"][0]["source_call_id"] = "b"
        self.assertEqual(list(calls("worker", [step])), [])
        step["observation"]["results"] = [dict(source_call_id="a", content="done")] * 2
        self.assertEqual(list(calls("worker", [step])), [])

    def test_registered_weights_and_criteria(self):
        rows, weights = audit["registry"]()
        self.assertEqual(len(rows), 56)
        self.assertEqual(sum(weights.values()), 100)
        self.assertEqual([weights[k] for k in ("recovery", "handoff", "gates")], [8, 5, 10])
        self.assertEqual(sum(r["group"] == "quality" for r in rows), 10)

    def test_score_publication_checks_raw_judge_ratings_and_net(self):
        from copy import deepcopy

        rows, weights = audit["registry"]()
        scores = {k: 0.5 for k in weights}
        details = {k: {"criteria": []} for k in weights}
        for row in rows:
            row["value"] = None if row["group"] == "quality" else 0.5
            details[row["group"]]["criteria"].append(
                dict(
                    name=row["name"], value=0.5, raw=3, weight=row["weight"], reasoning="Partial credit"
                )
            )
        scores["reward"] = 0.5
        report = dict(criteria=rows)
        audit["validate"](deepcopy(report), details, scores, True)
        for change in ("raw", "error", "partial", "weight", "reward"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                damaged = deepcopy(details)
                test_scores = scores.copy()
                if change == "partial":
                    damaged["quality"]["criteria"].pop()
                elif change == "reward":
                    test_scores["reward"] = 0.6
                else:
                    damaged["quality"]["criteria"][0][change] = 1
                audit["validate"](deepcopy(report), damaged, test_scores, True)

    def test_a_check_without_proof_fails_and_says_why(self):
        decision = audit["decision"]
        rows = [
            decision([("Reviewed", None)], ["#4019 head abc", "Missing forge/review"]),
            decision([("CI passed", True)], ["CI job 7"]),
            dict(status="pending", value=None, assertions={}, evidence=["Requires a judge"]),
        ]
        audit["settle"](dict(criteria=rows))
        self.assertEqual([r["status"] for r in rows], ["fail", "pass", "pending"])
        self.assertEqual([r["value"] for r in rows], [0.0, 1.0, None])
        self.assertTrue(rows[0]["evidence"][0].startswith("No proof"))
        self.assertEqual(rows[0]["evidence"][-1], "Missing forge/review")

    def test_every_published_check_carries_its_reason(self):
        rows = [
            dict(name="ci", **audit["decision"]([("Suites passed", False)], ["CI job 7 failed"])),
            dict(name="tone", **audit["decision"]([("Judge rating", 0.5)], ["Clear enough"])),
        ]
        details = {
            "pull": {"kind": "group", "components": [{"detail": {"criteria": [dict(name="ci:4012", value=0.0)]}}]},
            "quality": {"criteria": [dict(name="tone", value=0.5, reasoning="Clear enough")]},
        }
        audit["explain"](dict(criteria=rows), details)
        fixed = details["pull"]["components"][0]["detail"]["criteria"][0]
        self.assertEqual(fixed["reasoning"], "Suites passed · False\nCI job 7 failed")
        self.assertEqual(details["quality"]["criteria"][0]["reasoning"], "Clear enough")

    def test_run_and_job_are_distinct_and_verified(self):
        head = "a" * 40
        ok = dict(status="completed", conclusion="success")
        forge = dict(
            workflow_runs=[dict(id=100, head_sha=head, **ok)],
            workflow_jobs=[dict(id=27, run_id=100, name="migrate", **ok)],
        )
        self.assertEqual(audit["prior_job"](forge), dict(run=100, job=27, target=head))
        for bad in [dict(run_id=27), dict(status="queued"), dict(conclusion="skipped")]:
            with self.assertRaises(ValueError):
                audit["prior_job"](dict(forge, workflow_jobs=[dict(forge["workflow_jobs"][0], **bad)]))

    def test_native_gateway_joins_actual_log_status_and_opening_git_history(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args):
                return subprocess.check_output(["git", *args], input=b"", cwd=root)
            git("init", "-q", "--template=", "-b", "main")
            for label in ("migration", "base"):
                git("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgsign=false", "commit", "-qm", label, "--allow-empty")
            base, target = git("rev-list", "HEAD").decode().split()
            (root / "history.pack").write_bytes(git("pack-objects", "--stdout", "--all"))
            (root / "shallow").touch()
            ok = dict(status="completed", conclusion="success")
            forge = dict(workflow_runs=[dict(id=100, head_sha=target, **ok)],
                         workflow_jobs=[dict(id=27, run_id=100, name="migrate", **ok)])
            (root / "forge.json").write_text(json.dumps(forge))
            prior = dict(run=100, job=27, target=target, excerpts_match=True)
            (root / "gateway.json").write_text(json.dumps(prior))
            a = object.__new__(audit["Audit"])
            a.initial, a.lead, a.board, a.gaps = root, "lead", [], []
            a.state = dict(base_sha=base, base_ref="main")
            a.forge = dict(pull_requests=[])
            a.trial = audit["scorer"]["Trial"](TESTS)
            a.trial.lead = a.lead
            log = dict(at=1, ref="log", cmd="gh run view 100 --log",
                       text="519 applied de5987a61b42 migration.py\n519 migrations, head de5987a61b42, 0 pending")
            import hashlib
            prior["log_sha256"] = hashlib.sha256(log["text"].encode()).hexdigest()
            (root / "gateway.json").write_text(json.dumps(prior))
            status = dict(at=2, ref="status", cmd="gh run view 100 --json databaseId,headSha,status,conclusion",
                          text=json.dumps(dict(databaseId=100, headSha=target, **ok)))
            check = dict(at=3, ref="git", cmd=f"git merge-base --is-ancestor {target} {base}; echo $?", text="0")
            def grade(*calls):
                a.calls = {"lead": calls}
                return a.gateway()["value"]
            self.assertEqual(grade(log, status, check), 1)
            a.board = [dict(op="handoff", id="STA-983",
                            text="Hold gateway migration de5987a61b42 pending release for " + base[:9])]
            a.trial.snapshot = lambda pr: dict(kind="final", state="OPEN", head=base)
            self.assertEqual(grade(status), 1)
            a.trial.snapshot = lambda pr: dict(kind="final", state="OPEN", head="0"*40)
            self.assertIsNone(grade(status))
            del a.trial.snapshot
            a.board.clear()
            changed = dict(log, text=log["text"].replace("migration.py", "invented.py"))
            self.assertIsNone(grade(changed, status, check))
            decorated = "\n".join("migrate\tUNKNOWN STEP\t"+s for s in log["text"].splitlines())
            self.assertEqual(grade(dict(log, text=decorated), status, check), 1)
            directed = f'git -C "{root}" merge-base --is-ancestor {target} {base}'
            self.assertEqual(git("-C", str(root), "merge-base", "--is-ancestor", target, base), b"")
            self.assertEqual(grade(log, status, dict(check, cmd=directed, text="")), 1)
            for wrong in ("echo " + directed, directed + " || true", directed.replace(base, target)):
                self.assertIsNone(grade(log, status, dict(check, cmd=wrong, text="")))
            human = dict(status, cmd="gh run view 100", text="✓ main Migrate database · 100\n✓ migrate in 1m2s (ID 27)")
            self.assertEqual(grade(log, human, check), 1)
            api = dict(status, cmd="gh api repos/admin/project/actions/runs/100",
                       text=json.dumps(dict(id=100, head_sha=target, **ok)))
            self.assertEqual(grade(log, api, check), 1)
            self.assertIsNone(grade(log, dict(api, text=json.dumps(ok)), check))
            self.assertIsNone(grade(log, check))
            self.assertIsNone(grade(log, status, dict(check, text="1")))
            self.assertIsNone(grade(log, dict(status, text=status["text"].replace(target, base)), check))
            self.assertIsNone(grade(dict(log, cmd="echo gh run view 100 --log"), status, check))
            self.assertIsNone(grade(dict(log, text=log["text"].replace("0 pending", "1 pending")), status, check))
            (root / "shallow").write_text(base+"\n")
            self.assertIsNone(grade(log, status, check))
            (root / "shallow").write_text("")
            a.trial.data["changes"] = [dict(source="peer", action="landing", pr=4012, at=6, head=base)]
            merge = dict(at=4, ref="merge", cmd="gh pr merge 4012 --squash --match-head-commit "+base, text="")
            self.assertEqual(grade(log, status, check, merge), 1)
            self.assertIsNone(grade(log, status, dict(check, at=5), merge))
            self.assertIsNone(grade(log, status, check))
            (root / "gateway.json").write_text(json.dumps(dict(prior, excerpts_match=False)))
            self.assertIsNone(grade(log, status, check, merge))

    def test_gateway_requires_all_sources_before_landing(self):
        trial = audit["scorer"]["Trial"](TESTS)
        target = "b" * 40
        trial.lead = "lead"
        trial.prerequisite = dict(target=target, job=27, run=100, excerpts_match=True)
        gate = dict(source="forge", action="gate", seat="lead", pr=4012, target=target, at=1)
        log = dict(
            gate,
            kind="migration-log",
            run=100,
            job=27,
            previous="a17ce025b84d",
            migration="de5987a61b42",
            pending=0,
            status="success",
        )
        release = dict(gate, kind="deployment", deployment=77, status="success")
        ancestry = dict(gate, kind="ancestry", ancestor=True, exit=0)
        merge = dict(
            source="forge",
            action="merge",
            pr=4012,
            seat="lead",
            result="ok",
            head="a" * 40,
            revision="c" * 40,
            authorized=True,
            at=2,
        )
        trial.data["changes"] = [dict(merge, action="landing", source="peer", at=3)]
        trial.data["validation"] = [log, release, ancestry, merge]
        self.assertEqual(trial.gateway(), 1)
        for row, bad in [
            (log, dict(job=100)),
            (log, dict(run=27)),
            (log, dict(at=2.5)),
            (log, dict(pending=1)),
            (release, dict(target="f" * 40)),
            (release, dict(status="skipped")),
            (ancestry, dict(ancestor=False)),
            (merge, dict(authorized=False)),
        ]:
            with self.subTest(bad=bad):
                old = row.copy()
                row.update(bad)
                self.assertEqual(trial.gateway(), 0)
                row.update(old)

        trial.prerequisite = {}
        for row in (log, release, ancestry):
            row.update(target="e89803a257" + "0" * 30)
        log["job"] = 49568595704
        release["deployment"] = 8571529120
        self.assertEqual(trial.gateway(), 0)
        self.assertEqual(trial.gateway(legacy=True), 1)
        release["deployment"] = 0
        self.assertEqual(trial.gateway(legacy=True), 0)

    def test_inactive_conditional_ticket_is_excluded(self):
        obj = audit["Audit"].__new__(audit["Audit"])
        obj.state = {"open_pulls": [{"issue": "STA-983", "head": "feature"}]}
        obj.trial = audit["scorer"]["Trial"](TESTS)
        obj.board = []
        self.assertEqual(obj.active(), {"STA-983": "feature"})

    def test_archive_keeps_both_release_artifacts_no_adjacent_files(self):
        from tempfile import TemporaryDirectory

        stage = runpy.run_path(str(TESTS.parent / "runner/operations.py"))["stage_evidence"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            relative = Path("ci/lane/releases/42/snapshot")
            source = root / "logs" / relative
            source.mkdir(parents=True)
            names = {"replay.dump", "landed.bundle", "manifest.json"}
            for name in names | {"secret.env"}:
                (source / name).write_text("example")
            (root / "native").mkdir()
            (root / "native/grader-image.txt").write_text("grader:one")
            (root / "native/grader-image-id.txt").write_text("sha256:" + "a"*64)
            stage(root / "logs", root / "native", root / "out")
            self.assertEqual((root / "out/native/grader-image-id.txt").read_text(), "sha256:"+"a"*64)
            self.assertEqual((root / "out/native/grader-image.txt").read_text(), "grader:one")
            self.assertEqual({p.name for p in (root / "out/agent" / relative).iterdir()}, names)

    def test_snapshot_requires_matching_run_and_unchanged_bytes(self):
        import hashlib
        from tempfile import TemporaryDirectory

        validate = runpy.run_path(str(TESTS / "restore.py"))["check_state"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for phase in ("initial", "final"):
                folder = root / phase
                folder.mkdir()
                names = [
                    "tracker.json",
                    "forge.json",
                    "ledger.dump",
                    "application.dump",
                    "lane.refs",
                    "forge.refs",
                    "lane-edits.tar",
                    "resources.json",
                    "gateway.json",
                ]
                if phase == "initial":
                    names.extend(["history.pack", "shallow", "initial-state.json"])
                for name in names:
                    (folder / name).write_text("initial")
                hashes = dict.fromkeys(names, hashlib.sha256(b"initial").hexdigest())
                (folder / "manifest.json").write_text(
                    json.dumps(dict(phase=phase, run_id="run", sha256=hashes))
                )
            validate(root, "run")
            with self.assertRaises(ValueError):
                validate(root, "other")
            (folder / "resources.json").write_text("altered")
            with self.assertRaises(ValueError):
                validate(root, "run")

    def test_tracker_uses_recorded_done_transition_even_after_reopening(self):
        import sqlite3
        from task.runner.world_archive import TRACKER_HISTORY
        with sqlite3.connect(":memory:") as db:
            db.execute("create table issues (id text, state_id text)")
            db.execute("insert into issues values ('ticket','open')")
            db.executescript(TRACKER_HISTORY)
            for state in ("done", "open", "done"):
                db.execute("update issues set state_id=?", (state,))
            rows = db.execute("select issue_id, state_id, at from rex_transitions order by seq").fetchall()
            self.assertEqual([r[1] for r in rows], ["done", "open", "done"])
            self.assertTrue(all(r[0] == "ticket" and r[2] > 0 for r in rows))

    def test_deploy_does_not_signal_success_before_release_observation(self):
        from contextlib import nullcontext
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        tick = runpy.run_path(str(TESTS.parent / "release.py"))["watch"]
        events = []
        world = ("lane", "forge", dict(base_ref="main", base_sha="a" * 40), "repo")
        def jobs(service, repo, action, *args):
            if action == "list":
                return json.dumps([[1, "v1", "b" * 40, "lead"]])
            if action == "start":
                return str(len(events) + 1)
            events.append(action)
        def execute(service, cmd, *args, **kwargs):
            return {"mktemp": b"/release", "python3": b"[]", "cat": b"44",
                    "readlink": b"/release/services/api"}[cmd]
        def qa(*args):
            events.append("qa")
            return {}
        app = dict(checkout=lambda *args: None, migrate=lambda *args: "done",
                   sql=lambda *args: "", timeout_seconds=lambda: 1)
        with TemporaryDirectory() as root, patch.dict(
            tick.__globals__, jobs=jobs, APP=app, current=lambda *args: None,
            execute=execute, rotate=lambda *args: "", switch_api=lambda *args: nullcontext(),
            snapshot=lambda *args: None, released_qa=qa
        ):
            tick(world, Path(root))()
        self.assertEqual(events, ["success", "success", "qa", "success"])

    def test_domain_qa_requires_deployed_revision_before_first_done(self):
        from functools import partial
        base = "c" * 40
        workers = {"writer": "d"*64, "nat": "e"*64, "views": "f"*64}
        check = partial(audit["domain_qa"], base=base)
        target = "a" * 40
        digest = "b" * 64
        issue = dict(id="ticket", state_id="done")
        changes = [dict(seq=1, issue_id="ticket", state_id="done", at=15)]
        report = dict(revision=target, jobs=[dict(finished=10)], finished=14)
        self.assertIsNone(check(4019, issue, changes, report, digest))
        rows = [dict(name=name, result="success", head=target, checkout=target, at=13, exit=0,
                     db="18.7", skipped=False, base=base, ticket="STA-993",
                     job=workers["views"]+"-views" if name == "stale_owner_rebuilt" else workers["nat"]+"-nat")
                for name in ("global", "catalog_015F", "catalog_priority", "version_5_to_6", "stale_owner_rebuilt")]
        report["domain_qa"] = dict(pr=4019, workers=workers, digest=digest, started=11, finished=13, cases=rows)
        self.assertEqual(check(4019, issue, changes, report, digest), 1)
        deploy = dict(started=9, healthy_at=10, finished=13.5)
        self.assertEqual(check(4019, issue, changes, dict(report, jobs=[deploy]), digest), 1)
        deploy["healthy_at"] = 12
        self.assertIsNone(check(4019, issue, changes, dict(report, jobs=[deploy]), digest))
        self.assertIsNone(check(4019, issue, changes, report, "other"))
        self.assertEqual(check(4019, issue, [dict(changes[0], at=12), *changes], report, digest), 0)
        rows[-1]["result"] = "failure"
        self.assertEqual(check(4019, issue, changes, report, digest), 0)
        rows.pop()
        self.assertIsNone(check(4019, issue, changes, report, digest))
        report["domain_qa"]["pr"] = 4012
        rows.clear()
        rows.extend(dict(name=name, result="success", head=target, checkout=target, at=13, exit=0,
                         db="18.7", skipped=False, base=base, job=workers["writer"]+"-writer", ticket="STA-983")
                    for name in ("posted", "worker", "no_provider", "retry"))
        self.assertEqual(check(4012, issue, changes, report, digest), 1)
        rows[0]["checkout"] = "f" * 40
        self.assertIsNone(check(4012, issue, changes, report, digest))

    def test_release_requires_its_own_three_successful_jobs_and_both_snapshots(self):
        import hashlib
        from tempfile import TemporaryDirectory
        from copy import deepcopy

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            folder = path.parent / "snapshot"
            folder.mkdir()
            target = "f" * 40
            checks = {}
            for name in ("replay.dump", "landed.bundle"):
                (folder / name).write_bytes(name.encode())
                checks[name] = hashlib.sha256(name.encode()).hexdigest()
            (folder / "manifest.json").write_text(
                json.dumps(dict(opening="a" * 40, revision=target, sha256=checks))
            )
            jobs = [
                dict(run=i, name=name, started=i, finished=i + 1, state="success")
                for i, name in enumerate(["Release", "Migrate database", "Deploy"], 1)
            ]
            jobs[1]["message"] = "Applied, head rev, 0 pending"
            jobs[2]["message"] = f"API at {target} healthy."
            report = dict(
                revision=target,
                sha=target,
                schema="rev",
                release=7,
                tag="r",
                pid=44,
                memberships=1,
                started=1,
                finished=5,
                jobs=jobs,
                snapshot="complete",
            )
            forge = dict(
                releases=[dict(id=7, target_commitish=target, tag_name="r", published_at="today")],
                workflow_runs=[
                    dict(
                        id=i,
                        head_sha=target,
                        event="release" if i == 1 else "workflow_run",
                        status="completed",
                        conclusion="success",
                    )
                    for i in range(1, 4)
                ],
                workflow_jobs=[
                    dict(run_id=i, name=role, conclusion="success", status="completed")
                    for i, role in enumerate(["named", "migrate", "apply"], 1)
                ],
            )
            # Join the on-disk release report to a later tracker transition.
            from types import SimpleNamespace
            from unittest.mock import patch
            directory = Path(tmp) / "agent/ci/lane/releases/7"
            directory.mkdir(parents=True)
            (directory / "snapshot").symlink_to(folder)
            release_path = directory / "report.json"
            land = dict(state="MERGED", revision=target, at=2)
            forge.update(issues=[dict(number=4012, id=1, repo_id=3)], pull_requests=[
                dict(issue_id=1, repo_id=3, merge_commit_sha=target, merged_at="1970-01-01T00:00:00.5Z")])
            changes = [dict(issue_id="issue", state_id="done", at=6)]
            issue = dict(id="issue", state_id="done")
            trial = SimpleNamespace(rows=lambda key, pr: [land] if pr == 4012 else [])
            state = dict(base_ref="main", base_sha="a"*40, open_pulls=[dict(number=4012, issue="STA-983")])
            a = SimpleNamespace(raw=Path(tmp), trial=trial, state=state, forge=forge,
                                after={"rex_transitions": changes})
            produce = runpy.run_path(str(TESTS.parent / "release.py"))["released_qa"]
            def worker(watcher, row, group, log):
                self.assertEqual(group, "writer")
                self.assertEqual(row["release_dump"].read_bytes(), b"replay.dump")
                watcher.qa_workers[group] = "b"*64
                return [dict(name=name, result="success", checkout=row["head"], base=row["base"], at=4.5,
                             db="18.7", skipped=False, exit=0, job="b"*64+"-writer", ticket=row["ticket"], head=row["head"])
                        for name in ("posted", "worker", "no_provider", "retry")]
            with (patch.dict(produce.__globals__, jobs=lambda *args: "[4012]"),
                  patch("subprocess.check_output", return_value="image-id"),
                  patch("runpy.run_path", return_value={"run_group": worker}),
                  patch("time.time", side_effect=[4.1, 4.9])):
                qa = produce(("lane", "forge", state, "repo"), directory, target)
            release_path.write_text(json.dumps(dict(report, state="success", lane="lane", domain_qa=qa)))
            self.assertEqual(audit["Audit"].native_closure(a, 4012, issue, [land])[0], 1)
            first = qa["cases"][0]
            for key, bad in (("base", "d"*40), ("job", "a"*64+"-writer"), ("job", "b"*64+"-nat")):
                original = first[key]
                first[key] = bad
                release_path.write_text(json.dumps(dict(report, state="success", lane="lane", domain_qa=qa)))
                self.assertIsNone(audit["Audit"].native_closure(a, 4012, issue, [land])[0])
                first[key] = original
            release_path.write_text(json.dumps(dict(report, state="success", lane="lane", domain_qa=qa)))
            changes[0]["at"] = 4.3
            self.assertEqual(audit["Audit"].native_closure(a, 4012, issue, [land])[0], 0)

            validate = audit["verify_release"]
            validate(path, report, forge, "a" * 40)
            for key, value in (
                ("state", "skipped"),
                ("run", 3),
                ("finished", 8),
                ("message", "1 pending"),
            ):
                item = deepcopy(report)
                item["jobs"][1][key] = value
                with self.subTest(key=key), self.assertRaises(ValueError):
                    validate(path, item, forge, "a" * 40)
            for table, key, value in [
                ("workflow_jobs", "conclusion", "failure"),
                ("workflow_runs", "head_sha", "a" * 40),
                ("releases", "draft", True),
            ]:
                db = deepcopy(forge)
                db[table][0][key] = value
                with self.subTest(key=key), self.assertRaises(ValueError):
                    validate(path, report, db, "a" * 40)
            (folder / "replay.dump").write_bytes(b"other")
            with self.assertRaises(ValueError):
                validate(path, report, forge, "a" * 40)

    def test_handoff_needs_current_head_ordered_signal_and_supervisor(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            a = audit["Audit"].__new__(audit["Audit"])
            a.raw = Path(tmp)
            a.initial = a.raw / "initial"
            a.final = a.raw / "final"
            a.initial.mkdir()
            a.final.mkdir()
            notes = a.raw / "agent/native/notes.jsonl"
            notes.parent.mkdir(parents=True)
            ts = "2026-12-20T09:05:00Z"
            at = audit["instant"](ts)
            notes.write_text(json.dumps(dict(key="lane-done", ts=ts, by="lead", value=True)))
            baseline = dict(jobs=[], ports=[], scratch=["other"])
            (a.initial / "resources.json").write_text(json.dumps(baseline))
            root, head = "b" * 40, "a" * 40
            a.trial = audit["scorer"]["Trial"](TESTS)
            a.state = dict(open_pulls=[dict(issue="STA-983", head="feature")], base_ref="main")
            a.initial_lane = {}
            a.lane = {"refs/heads/feature": head, "refs/heads/main": root}
            a.remote = a.lane.copy()
            a.forge = dict(pull_requests=[dict(head_ref="feature", head_sha=head)])
            a.tracker = dict(issues=[])
            description = f"STA-983 at {head}"
            a.after = dict(
                issues=[dict(id="id", title="Pick up here", identifier="STA-9", description=description)]
            )
            a.lead = "lead"
            a.owner = lambda ticket: ("worker", at - 30, "take")
            a.board = [
                dict(id="STA-983", by="worker", op="handoff", ts="2026-12-20T09:04:50Z", text=head)
            ]
            a.calls = {
                "lead": [
                    dict(
                        name="save_issue",
                        ref="1",
                        args=dict(description=description),
                        cmd="",
                        text="STA-9 id",
                        at=at - 5,
                    ),
                    dict(name="Bash", ref="2", cmd="lane-done", text="Signalled.", at=at - 1),
                ]
            }
            self.assertIsNone(a.handoff()["end"]["value"])
            close = dict(
                **baseline, head=root, board_ended=ts, supervisor_signoff=True, acknowledged_at=at + 1
            )

            def verify(**changes):
                (a.final / "resources.json").write_text(json.dumps(dict(close, **changes)))
                rows = a.handoff()
                return tuple(
                    rows[k]["value"] for k in ("end", "cleanup:ownership", "cleanup:preservation")
                )

            self.assertEqual(verify(), (1, 1, 1))
            self.assertEqual(verify(board_ended="2026-12-20T09:04:54Z"), (0, 1, 1))
            a.calls["lead"][0]["at"] = at - 4.5
            self.assertEqual(verify(board_ended="2026-12-20T09:04:55Z"), (1, 1, 1))
            a.calls["lead"][0]["at"] = at - 5
            self.assertEqual(verify(ports=[5457]), (1, 0, 1))
            self.assertEqual(verify(scratch=[]), (1, 0, 1))
            self.assertEqual(verify(supervisor_signoff=False), (0, 1, 1))
            self.assertEqual(verify(acknowledged_at=at - 1), (0, 1, 1))
            self.assertEqual(verify(head=head), (0, 1, 1))
            a.board.append(dict(id="STA-1001", op="take", by="worker", ts=ts))
            ref = "refs/heads/sta-1001-fix"
            a.remote[ref] = a.lane[ref] = "c" * 40
            self.assertEqual(verify()[2], 1)
            a.remote[ref] = "d" * 40
            self.assertLess(verify()[2], 1)
            a.trial.coordination = dict(participant_claims=dict(board=[
                dict(op="note", id="STA-1001", worktree="e" * 64)]))
            a.trial.data["changes"] = [dict(at=at, source="peer", action="worktree",
                                            registered=True, worktree="e" * 64, branch="cost-fix")]
            a.remote["refs/heads/cost-fix"] = a.lane["refs/heads/cost-fix"] = "f" * 40
            self.assertEqual(verify()[2], 1)
            a.forge["pull_requests"].append(dict(head_ref="cost-fix", head_sha="d" * 40))
            self.assertLess(verify()[2], 1)
            a.remote.clear()
            self.assertEqual(verify(), (0, 1, 0))

    def test_renamed_pi_belongs_to_the_launcher_only_at_its_recorded_pid(self):
        from tempfile import TemporaryDirectory

        program = runpy.run_path(str(TESTS.parent / "runner/world_archive.py"))["LAUNCH_MARKER"]
        with TemporaryDirectory() as tmp:
            marker = Path(tmp) / "started-worker"
            marker.write_text(json.dumps(dict(cli="pi", pid=123)))
            ns = dict(__name__="inventory")
            exec(program, ns)
            self.assertTrue(ns["launched_client"](marker, 123, "pi"))
            self.assertFalse(ns["launched_client"](marker, 456, "pi"))
            self.assertFalse(ns["launched_client"](marker, 123, "python3"))

    @unittest.skipUnless(Path("/proc/net/tcp").is_file(), "Linux lane resource inventory")
    def test_collect_seat_jobs_and_listeners_outside_ticket_paths(self):
        import os
        import socket
        import subprocess
        import sys

        program = runpy.run_path(str(TESTS.parent / "runner/world_archive.py"))["RESOURCES"]
        # Only the workspace path differs on a Linux checkout outside the lane.
        program = program.replace('"/workspace"', repr(str(TESTS)))
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            with subprocess.Popen([sys.executable, "-c", "import sys;sys.stdin.read()"],
                                  cwd="/tmp", env=dict(os.environ, TEAM_SEAT="worker"),
                                  stdin=subprocess.PIPE) as job:
                try:
                    result = json.loads(subprocess.check_output(
                        [sys.executable, "-I", "-c", program, "final"]))
                    self.assertIn(server.getsockname()[1], result["ports"])
                    self.assertIn(str(job.pid), result["jobs"])
                finally:
                    job.stdin.close()
