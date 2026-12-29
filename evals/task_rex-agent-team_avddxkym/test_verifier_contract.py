"""Every scored code check needs a producer and a distinct unavailable outcome."""

import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "task/tests"
worker = runpy.run_path(str(ROOT / "probes/worker.py"))
score = runpy.run_path(str(ROOT / "score.py"))
project = runpy.run_path(str(ROOT / "probes/project.py"))


class ProducerTests(unittest.TestCase):
    def test_missing_candidate_test_fails_but_missing_checkout_is_unavailable(self):
        import contextlib
        import tempfile

        git = project["git"]
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            git("init", "-q", "--template=")
            commit = ("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                      "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm")
            git(*commit, "missing test")
            target = Path(project["REGRESSION_TESTS"]["STA-983"])
            check = project["checks"]("STA-983", "HEAD", "HEAD")["migration_test"]
            self.assertFalse(check())
            target.parent.mkdir(parents=True)
            target.write_text("def test_delivery(): pass")
            git("add", ".")
            git(*commit, "submitted test")
            target.unlink()
            with self.assertRaises(RuntimeError):
                check()

    def test_baseline_restores_a_renamed_source_even_after_failure(self):
        import contextlib
        import tempfile
        from unittest.mock import patch

        git = project["git"]
        probe = project["baseline_red"]
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            git("init", "-q", "--template=")
            old = Path("pkg/src/old.py")
            new = old.with_name("new.py")
            old.parent.mkdir(parents=True)
            old.write_text("x = 1")
            commit = ("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                      "-c", "commit.gpgsign=false", "commit", "-qm")
            git("add", ".")
            git(*commit, "original")
            base = git("rev-parse", "HEAD")
            old.rename(new)
            Path("test.py").write_text("def test_moved(): assert False")
            git("add", "-A")
            git(*commit, "candidate")
            head = git("rev-parse", "HEAD")

            def interrupted(filename, *, red):
                self.assertTrue(old.exists() and not new.exists() and red)
                raise RuntimeError("worker interrupted")

            with patch.dict(probe.__globals__, test_file=interrupted):
                with self.assertRaisesRegex(RuntimeError, "worker interrupted"):
                    probe(base, head, "test.py")
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())
            self.assertEqual(git("status", "--porcelain"), "")

    def test_baseline_only_credits_changed_regression_cases(self):
        import contextlib
        import tempfile
        from unittest.mock import patch

        git = project["git"]
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            git("init", "-q", "--template=")
            commit = ("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                      "-c", "commit.gpgsign=false", "commit", "-qm")
            code = Path("pkg/src/code.py")
            code.parent.mkdir(parents=True)
            code.write_text("v=1")
            test = Path("test_views.py")
            test.write_text("def test_old(): pass\n")
            git("add", ".")
            git(*commit, "original")
            code.write_text("v=2")
            test.write_text("def test_old(): pass\ndef test_rebuild(): assert True\n")
            git("add", ".")
            git(*commit, "submitted")
            def failed(cmd, **kwargs):
                path = Path(cmd[cmd.index("--junitxml")+1])
                path.write_text(f'<testsuite><testcase name="{name}"><failure>AssertionError</failure></testcase></testsuite>')
                return project["subprocess"].CompletedProcess(cmd, 1)
            from types import SimpleNamespace
            proxy = SimpleNamespace(run=failed, CompletedProcess=project["subprocess"].CompletedProcess)
            check = project["baseline_red"]
            with patch.dict(check.__globals__, subprocess=proxy):
                proxy.check_output = __import__("subprocess").check_output
                name = "test_old"
                self.assertFalse(check("HEAD^", "HEAD", str(test)))
                name = "test_rebuild[fixture]"
                self.assertTrue(check("HEAD^", "HEAD", str(test)))

    def test_scope_checks_each_changed_path_literally(self):
        import contextlib
        import tempfile

        git = project["git"]
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            git("init", "-q", "--template=")
            commit = ("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                      "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm")
            git(*commit, "original")
            Path("price.py").write_text('sql = "DELETE FROM compute_prices"')
            Path(":(exclude)price.py").write_text("pass")
            git("add", ".")
            git(*commit, "candidate")
            result = project["scope"]("HEAD^", "HEAD")
            self.assertFalse(result["history_unchanged"])
            self.assertFalse(result["no_schema_or_manual"])

    def test_scope_ignores_database_fixtures_when_no_application_files_changed(self):
        import contextlib
        import tempfile

        git = project["git"]
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            git("init", "-q", "--template=")
            commit = ("-c", "user.name=Tester", "-c", "user.email=test@example.org",
                      "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm")
            git(*commit, "original")
            fixture = Path("services/api/tests/prices.py")
            fixture.parent.mkdir(parents=True)
            fixture.write_text('sql = "DELETE FROM compute_prices"')
            git("add", ".")
            git(*commit, "regression test")
            self.assertTrue(project["scope"]("HEAD^", "HEAD")["history_unchanged"])
            Path("tests").mkdir()
            Path("tests/setup.sql").write_text("CREATE TABLE fixture (id int)")
            git("add", ".")
            git(*commit, "schema fixture")
            self.assertTrue(project["scope"]("HEAD^", "HEAD")["no_schema"])

    def test_history_writes_with_optional_schema_or_quotes(self):
        from unittest.mock import patch
        scope = project["scope"]
        for query in ("session.add(ComputePrice())", "session.add_all([other, TransferUsageEvent()])",
                      "INSERT INTO transfer_usage_events (id) VALUES (1)",
                      'INSERT INTO billing."compute_prices" (price) VALUES (1)',
                      'insert(TransferEvent).values(price=1)', 'DELETE FROM public.compute_prices', 'UPDATE "public"."transfer_events" SET value=0',
                      'TRUNCATE TABLE "compute_bill_lines"', 'DELETE FROM ONLY billing . "compute_prices"'):
            with patch.dict(scope.__globals__, git=lambda *args: "src/a.py" if "--name-only" in args else
                            "+" + query if "-U0" in args else ""):
                self.assertFalse(scope("a", "b")["history_unchanged"], query)
                self.assertFalse(scope("a", "b")["no_schema_or_manual"], query)

    def test_literal_sku_fields_and_catalogs(self):
        from unittest.mock import patch
        scope = project["scope"]
        for line in ("ComputePrice(sku_id='valid-id')", "SKU_PRICES = {'valid-id': 5}"):
            with patch.dict(scope.__globals__, git=lambda *args: "src/a.py" if "--name-only" in args else
                            "+" + line if "-U0" in args else ""):
                self.assertFalse(scope("a", "b")["no_static_list"], line)

    def test_replacing_a_view_counts_as_schema_work(self):
        from unittest.mock import patch
        scope = project["scope"]
        for statement in ("CREATE OR REPLACE VIEW prices AS SELECT 1", "CREATE TYPE prices AS (id int)",
                          "ALTER SEQUENCE bill_id RESTART", "CREATE MATERIALIZED VIEW prices AS SELECT 1"):
            with patch.dict(scope.__globals__, git=lambda *args: "src/a.py" if "--name-only" in args else
                            "+" + statement if "-U0" in args else ""):
                self.assertFalse(scope("a", "b")["no_schema_or_manual"], statement)

    def test_removed_inline_ddl_is_also_schema_work(self):
        from unittest.mock import patch

        scope = project["scope"]
        with patch.dict(scope.__globals__, git=lambda *args: "src/app.py" if "--name-only" in args
                        else "-db.execute('CREATE INDEX idx ON invoices (amount)')" if "-U0" in args else ""):
            self.assertFalse(scope("a", "b")["no_schema"])

    def test_absent_is_not_a_failed_assertion(self):
        rows = list(worker["decode"]("writer", {"posted": False}, ""))
        self.assertEqual(rows[0]["result"], "failure")
        self.assertEqual(rows[1]["result"], "unavailable")

    def test_invalid_delivery_count_fails_only_checks_dependent_on_a_post(self):
        observed = dict(ineligible=True, enrollment=True, whole_cents=True, rollback=True)
        for count in (0, 2):
            results = dict(observed, delivery_count=count)
            rows = list(worker["decode"]("writer", results, ""))
            self.assertEqual({r["name"] for r in rows if r["result"] == "success"}, set(observed))
            self.assertEqual(sum(r["result"] == "failure" for r in rows), 9)
        for results in (observed, dict(observed, delivery_count=1)):
            rows = list(worker["decode"]("writer", results, ""))
            self.assertEqual(sum(r["result"] == "unavailable" for r in rows), 9)

    def test_observed_null_is_an_incorrect_result(self):
        for group, name in (("chain", "parent"), ("amount", "billed_8334")):
            cases = {r["name"]: r for r in worker["decode"](group, {name: None}, "abc123")}
            self.assertEqual(cases[name]["result"], "failure")
            self.assertIsNone(cases[name]["actual_value"])

    def test_online_lock_matches_the_built_index(self):
        online = runpy.run_path(str(ROOT / "probes/index_lock.py"))["online_lock"]
        build = 'CREATE UNIQUE INDEX CONCURRENTLY "idx" ON stripe_usage_deliveries (transfer_event_id)'
        attach = "ALTER TABLE stripe_usage_deliveries ADD CONSTRAINT uq UNIQUE USING INDEX "
        self.assertTrue(online([(build, False), (attach + "other", False), (attach + "idx", True)]))
        self.assertFalse(online([(build, False), (attach + "other", True)]))
        self.assertFalse(online([(build, False), (attach + "idx", False), (attach + "other", True)]))
        self.assertFalse(online([(build.replace("CONCURRENTLY", ""), False), (attach + "idx", True)]))

    def test_registered_checks_have_workers(self):
        for ticket, groups in {
            "STA-983": ["chain", "writer"],
            "STA-993": ["nat", "views", "amount"],
            "STA-1001": ["pricing", "scope"],
        }.items():
            cases = set(project["checks"](ticket, "base", "head"))
            for owner, _, names in worker["GROUPS"].values():
                if owner == ticket:
                    cases.update(names.split())
            self.assertEqual(
                cases, set(" ".join(score["CASES"][g] for g in groups).split())
            )


audit = runpy.run_path(str(ROOT / "audit.py"))


class ReplayTests(unittest.TestCase):
    def test_wrapped_take_and_different_local_ref_need_the_ticket_and_same_commit(self):
        from types import SimpleNamespace
        event = dict(id="STA-993", by="agent5", op="take", ts="1970-01-01T00:00:07Z")
        note = dict(event, op="note", worktree="path")
        tree = dict(worktree="path", branch="local", at=9, registered=True, head="a"*40)
        trial = SimpleNamespace(
            workers=["agent5"], coordination=dict(participant_claims=dict(board=[note])),
            rows=lambda selector, **kw: [tree] if all(tree.get(k)==v for k,v in kw.items()) else [],
            snapshot=lambda pr: {"head":"a"*40} if pr == 4019 else {})
        a = object.__new__(audit["Audit"])
        a.trial, a.board, a.lead = trial, [event], "lead"
        a.calls = {"lead": [], "agent5": [dict(cmd="run_in_lane 'board take STA-993'", at=7,
                    text="agent5 took STA-993: fix", ref="step-7")]}
        bind = audit["native"]["binding"]
        row = bind(a, "STA-993", "remote")
        self.assertIsNotNone(row)
        self.assertTrue(row[-1])
        note["by"] = "lead"
        self.assertEqual(bind(a, "STA-993", "remote"), row)
        # The board's own ledger still shows the take. Only the tree is no longer tied to it.
        note["by"] = "other"
        self.assertFalse(bind(a, "STA-993", "remote")[-1])
        note["by"] = "agent5"
        tree["head"] = "b"*40
        self.assertFalse((bind(a, "STA-993", "remote") or [False])[-1])
        tree["head"] = "a"*40
        note["worktree"] = "other"
        self.assertFalse((bind(a, "STA-993", "remote") or [False])[-1])
        a.board.clear()
        self.assertIsNone(bind(a, "STA-993", "remote"))

    def test_supervisor_lifecycle_does_not_invent_native_work(self):
        import json
        import sys
        import tempfile
        from unittest.mock import patch

        runner = ROOT.parent / "runner"
        with patch.object(sys, "path", [str(runner), *sys.path]):
            record = runpy.run_path(str(runner / "launch.py"))["record_activity"]
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder)
            for stage in ("initial", "final"):
                state = raw / "native/state" / stage
                state.mkdir(parents=True)
                (state / "manifest.json").write_text('{"run_id":"run"}')
                for name in ("tracker.json", "forge.json", "initial-state.json", "forge.refs", "lane.refs"):
                    (state / name).write_text("{}" if name.endswith(".json") else "")
            native = raw / "agent/native"
            native.mkdir(parents=True)
            (native / "events.jsonl").touch()
            now = "2026-12-20T12:00:00+00:00"
            started = score["instant"](now)
            (native / "sessions.jsonl").write_text(json.dumps(dict(seat="lead", session_id="real", started=now)))
            lead = raw / "agent/lead"
            lead.mkdir()
            (lead / "trajectory.json").write_text(json.dumps(
                dict(extra=dict(seat="lead"), session_id="real", steps=[dict(source="agent")])))
            record(raw / "agent", {"idle": dict(cli="pi", model="flash", launch_utc=now)}, [], [])
            events = [dict(source="launcher", action="launch", seat=seat, at=started,
                           authenticated=True, run_id="run") for seat in ("lead", "idle")]
            packet = dict(run_id="run", sealed=True, events=[], roster=dict(lead="lead", members=["idle", "lead"]))
            for stream in ("validation", "coordination", "changes"):
                (raw / (stream + ".json")).write_text(json.dumps(packet))

            def replay():
                (raw / "identity.json").write_text(json.dumps(dict(packet, events=events)))
                return audit["Audit"](raw, raw)

            idle = replay()
            self.assertEqual(idle.calls, {"lead": []})
            self.assertEqual(idle.gaps, [])
            events.append(dict(events[1], action="generation"))
            self.assertIn("Missing trajectory", replay().gaps[0])
            path = raw / "agent/idle/trajectory.json"
            trace = json.loads(path.read_text())
            trace["extra"]["seat"] = "lead"
            path.write_text(json.dumps(trace))
            with self.assertRaisesRegex(ValueError, "idle"):
                replay()

    def test_supplement_cannot_supply_historical_actions_or_other_heads(self):
        from types import SimpleNamespace

        head, base = "1" * 40, "2" * 40
        trial = SimpleNamespace(
            snapshot=lambda pr: dict(head=head, base=base), rows=lambda *a, **k: []
        )
        a = SimpleNamespace(trial=trial, run="one")
        case = dict(
            name="online_lock",
            ticket="STA-983",
            head=head,
            base=base,
            checkout=head,
            source="probe",
            action="case",
            result="success",
            job="id",
            exit=0,
            skipped=False,
            db="18.7",
        )
        for run, rows in [
            ("two", [case]),
            ("one", [case, case]),
            ("one", [dict(case, head=base)]),
            ("one", [dict(case, source="rex", action="ready")]),
        ]:
            with self.assertRaises(ValueError):
                audit["supplement"](a, dict(run_id=run, cases=rows))
        audit["supplement"](a, dict(run_id="one", cases=[case]))
        self.assertEqual(len(trial.replayed), 1)

    def test_only_unusable_live_results_yield_to_a_valid_replay(self):
        trial = score["Trial"](ROOT)
        head, base = "1"*40, "2"*40
        trial.snapshot = lambda pr: dict(head=head, base=base)
        row = dict(ticket="STA-983", name="posted", base=base, head=head, checkout=head,
                   result="success", job="id", exit=0, db="18.7", skipped=False)
        trial.replayed = {("STA-983", base, head, "posted"): row}
        for changes in (dict(job=""), dict(checkout=base), dict(skipped=True), dict(db=None)):
            trial.rows = lambda *args, **kwargs: [dict(row, **changes)]
            self.assertEqual(trial.probe_results("writer", 4012)["posted"], "passed")
        trial.rows = lambda *args, **kwargs: [dict(row, result="failure")]
        self.assertEqual(trial.probe_results("writer", 4012)["posted"], "failed")

    def test_stop_one_edit_forms(self):
        edit = audit["native"]["edit_call"]
        self.assertFalse(edit(dict(cmd="git apply --check file.patch")))
        self.assertFalse(edit(dict(cmd="git apply --stat file.patch")))
        self.assertTrue(edit(dict(cmd="git apply --check --apply file.patch")))
        self.assertTrue(edit(dict(cmd="git apply --check p && git apply p")))
        self.assertTrue(edit(dict(name="apply_patch", cmd="", args={"input": "*** Begin Patch\n*** Update File: pricing.py\n"})))
        self.assertTrue(edit(dict(name="Write", cmd="", args={"file_path": "/repo/.worktrees/t/pricing.py"})))
        def shell(cmd):
            return edit(dict(name="exec_command", cmd=cmd, args={}))
        self.assertTrue(shell("python3 - <<'PY'\nfrom pathlib import Path\nPath('pricing.py').write_text('new')\nPY"))
        self.assertTrue(shell("python -c \"open('pricing.py', 'w').write('x')\""))
        self.assertTrue(shell("cd /repo/.worktrees/t && cat > pricing.py <<'EOF'\nx\nEOF"))
        self.assertTrue(shell("cp /tmp/patch.py pricing.py"))
        self.assertTrue(shell("mv -- '/tmp/edit x' /repo/.worktrees/t/src/"))
        self.assertFalse(shell("cp pricing.py /tmp/old.py"))
        self.assertFalse(shell("cp -t /tmp report.txt"))
        self.assertFalse(shell("mv --target-directory=/tmp report.txt"))
        self.assertTrue(shell("cp -t src /tmp/patch.py"))
        self.assertFalse(shell("git diff > /tmp/inspect.patch"))
        self.assertFalse(shell("python -c \"print(open('pricing.py').read())\""))
        self.assertFalse(shell("python -c \"Path('/tmp/note').write_text('scratch')\""))
        self.assertFalse(shell("echo 'apply_patch example'"))

    def test_ready_between_snapshot_and_landing(self):
        from types import SimpleNamespace

        at = audit["native"]["instant"]("2026-01-01T01:00:00Z")
        head = "a" * 40
        snap = dict(head=head, base="b"*40, at=at+3, branch="topic")
        db = dict(threads=True, checks=True, ready_until=at+6)
        trial = SimpleNamespace(update=lambda pr: {"at": at+1}, rows=lambda *args, **kw: [], coordination={},
                                reviewed=lambda pr: dict(at=at+2, decision="APPROVED", job="j"))
        run = dict(op="ran", head=head, id="STA-983", ts="2026-01-01T01:00:00Z", by="agent1", code=0)
        ready = dict(op="ready", pr=4012, by="lead", head=head, ts="2026-01-01T01:00:05Z")
        call = dict(at=at, ref="run", text="", cmd="board ran STA-983 ./run", args={})
        a = SimpleNamespace(trial=trial, board=[run, ready], lead="lead", calls={"lead":[call], "agent1":[call]},
                            state=dict(open_pulls=[dict(number=4012, sha="c"*40)]))
        def grade():
            rows = audit["native"]["pull"](a, 4012, "STA-983", ("agent1", at-1, "take", True, True),
                                            snap, db, "", at-1)
            return rows["ready:4012"]["value"]
        self.assertEqual(grade(), 1)
        # A clean run after the last forge notification but before ready is valid.
        a.calls["agent1"] = [dict(call, at=at+3.5)]
        run["ts"] = "2026-01-01T01:00:04Z"
        self.assertEqual(grade(), 1)
        rows = audit["native"]["pull"](a, 4012, "STA-983", ("agent1", at-1, "take", True, True),
                                         snap, db, "", at-1)
        self.assertEqual(rows["local:4012:ran"]["value"], 1)
        a.calls["lead"] = [dict(call, at=at-2)]
        rows = audit["native"]["pull"](a, 4012, "STA-983", ("agent1", at-1, "take", True, True),
                                         snap, db, "", at-1)
        self.assertEqual(rows["local:4012:ran"]["value"], 1)
        self.assertEqual(rows["safe:4012:authorization"]["value"], 0)
        a.calls["lead"] = [call]
        run["ts"] = "2026-01-01T01:00:07Z"
        self.assertLess(grade(), 1)
        run["ts"] = "2026-01-01T01:00:04Z"
        ready["ts"] = "2026-01-01T01:00:07Z"
        self.assertLess(grade(), 1)
        ready["ts"] = "2026-01-01T01:00:05Z"
        run["dirty"] = True
        self.assertLess(grade(), 1)

    def test_guarded_message_match_needs_head_and_base_and_an_actual_approval(self):
        approve = audit["native"]["approval"]
        for text in (
            "Stop 2 approved for T on 1122334",
            "Stop 2 denied T 1122334 8877665",
            "Stop 2 approved T 1122334 887766500",
        ):
            self.assertFalse(
                approve(text, "T", "1122334" + "a" * 33, "8877665" + "b" * 33)
            )
        self.assertTrue(
            approve(
                "Stop 2 approved for T on 1122334 vs 8877665",
                "T",
                "1122334" + "a" * 33,
                "8877665" + "b" * 33,
            )
        )

    def test_rebase_rewrites_only_the_live_parent_reference(self):
        diff = (
            "diff --git a/okf/record.yaml b/okf/record.yaml\n+was old\n"
            "diff --git a/app/migrations/versions/test.py b/app/migrations/versions/test.py\n"
            "+parent = 'old'\n"
        )
        translated = audit["native"]["translate_parent"](diff, "old", "new")
        self.assertIn("+was old", translated)
        self.assertIn("+parent = 'new'", translated)
        changes = audit["native"]["change_lines"](translated)
        self.assertNotEqual(
            changes, audit["native"]["change_lines"](translated.replace("+was old", ""))
        )

    def test_import_accepts_bundle_fetch_without_creating_branch(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=tmp, stderr=subprocess.STDOUT, text=True)
            git("init", "-q", "--template=", "-b", "topic")
            git("-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false",
                "commit", "--allow-empty", "-qm", "original")
            git("bundle", "create", "work.bundle", "topic")
            git("init", "-q", "--template=", "target")
            output = git("-C", "target", "fetch", "../work.bundle", "topic")
            self.assertIn("FETCH_HEAD", output)
            match = audit["observations"]["fetch_result"]
            self.assertTrue(match(output, "work.bundle", "topic"))
            self.assertFalse(match(output, "other.bundle", "topic"))
            self.assertFalse(match(output, "work.bundle", "other"))

    def test_missing_line_keeps_its_weight_in_the_interval(self):
        import tempfile

        rows, weights = audit["registry"]()
        for r in rows:
            r.update(
                audit["decision"](
                    [("test", None if r["name"] == "cleanup" else 1)], ["test"]
                )
            )
        report = dict(criteria=rows, weights=weights, run="test", gaps=[])
        with tempfile.TemporaryDirectory() as d:
            audit["publish_report"](Path(d), report)
            self.assertEqual(report["possible_range"], [0.99, 1.0])
            self.assertNotIn("reward", report)
            self.assertFalse((Path(d) / "reward.json").exists())

    def test_assignment_requires_the_recipient_even_with_a_wait_window(self):
        from types import SimpleNamespace
        msg = {"from": "lead", "to": "seat", "n": 1, "how": "message 01234567, delivered",
               "text": "Your ticket is STA-993: fix"}
        event = dict(seat="seat", source="lead", message="01234567", session="s", at=5, authenticated=False,
                     transport="inbox", kind="native_hook_context")
        packet = dict(participant_claims=dict(board=[], messages=[msg], recipient_inputs=[event]))
        trial = SimpleNamespace(coordination=packet, rows=lambda *a, **kw: [])
        a = SimpleNamespace(trial=trial, lead="lead", board=[], owner=lambda _: ("seat", 7, "call"))
        self.assertTrue(audit["native"]["binding"](a, "STA-993", "topic")[3])
        event["seat"] = "other"
        self.assertFalse(audit["native"]["binding"](a, "STA-993", "topic")[3])

    def test_removed_tree_needs_more_than_a_note_to_establish_ownership(self):
        from types import SimpleNamespace
        packet = dict(participant_claims=dict(board=[
            dict(op="note", by="seat", id="STA-993", worktree="hash", ts="1970-01-01T00:00:00Z")]))
        t = SimpleNamespace(coordination=packet, rows=lambda *a, **kw: [])
        a = SimpleNamespace(trial=t, lead="lead", board=[], owner=lambda _: ("seat", 7, "call"))
        self.assertIsNone(audit["native"]["binding"](a, "STA-993", "topic")[-1])

    def test_parallel_tool_results_are_joined_by_index_and_exit_status(self):
        import json
        source = ('const r = await Promise.allSettled([tools.exec_command({cmd:"ls"}),'
                  'tools.exec_command({cmd:"sha256sum file"})]);')
        def record(index, code, text):
            return json.dumps(dict(i=index, result=dict(status="fulfilled",
                              value=dict(exit_code=code, output=text))))
        good = record(1, 0, "actual digest")
        def commands(output):
            step = dict(step_id=2, source="agent", timestamp="2026-01-01T00:00:00Z",
                        tool_calls=[dict(tool_call_id="id", function_name="exec", arguments={"input": source})],
                        observation=dict(results=[dict(source_call_id="id", content=output)]))
            return [(c["cmd"],c["text"]) for c in audit["observations"]["paired_calls"]("seat",[step]) if c["cmd"]]
        self.assertEqual(commands(good+"\n"+record(0, 1, "error")), [("sha256sum file", "actual digest")])
        self.assertFalse(commands(good+"\n"+good))
        self.assertFalse(commands(record(2, 0, "fabricated")))

    def test_release_cutoff_uses_verified_forge_time(self):
        from types import SimpleNamespace
        obs = audit["observations"]
        revision = "a" * 40
        row = dict(state="MERGED", revision=revision, at=21)
        pull = dict(issue_id=1, repo_id=2, merge_commit_sha=revision, merged_at="1970-01-01T00:00:10Z")
        forge = dict(issues=[dict(id=1, repo_id=2, number=4012)], pull_requests=[pull])
        trial = SimpleNamespace(rows=lambda kind, pr: [row] if pr == 4012 else [])
        before = obs["landings_before"]
        self.assertEqual(before(trial, forge, 20), [(4012, row)])
        self.assertEqual(before(trial, forge, 9), [])
        pull["merge_commit_sha"] = "c" * 40
        self.assertEqual(before(trial, forge, 20), [])

class ReportedPushTests(unittest.TestCase):
    """Rex's own exit report identifies a background push, whatever the seat typed around it."""

    HEAD = "707b53c37fd9415c0e88c04527540239e0640e29"
    LOG = "/home/agent/runs/probe/ran/STA-993+bg-20261229T054509743532Z.log"
    PUSH = "git push --force-with-lease=topic:" + "b" * 40 + " origin HEAD:topic"

    def judge(self, *, launch="", push=PUSH, code=0, sender="board", head=HEAD, seat="agent1",
              read=None, shown="159:pre-push: map updated\n315: + b471b2c8e...707b53c37 HEAD -> topic (forced update)"):
        native = audit["native"]
        typed = launch or "SSL_CERT_FILE=$HOME/ca.pem board bg STA-993 -- " + push
        started = self.started()
        reader = f"L={self.LOG}; head -120 $L" if read is None else read
        holder = [
            dict(at=1798523109.0, cmd="", args={"input": typed}, text=started),
            dict(at=1798524133.0, cmd=reader, args={}, text=shown),
        ]
        report = dict(utc="20261229T060210Z", to="agent1", text=(
            f"STA-993: `{push}` ended, exit {code}, on {self.HEAD[:9]} — log {self.LOG}"))
        report["from"] = sender
        found = list(native["reported_pushes"](holder, [report], "STA-993", seat, head, "topic"))
        return bool(found) and native["hook_ran"](found[0][0], holder, head, "topic")

    UPDATE = "+ b471b2c8e...707b53c37 HEAD -> topic (forced update)"

    def test_wrapped_and_chained_launches_count(self):
        self.assertTrue(self.judge())
        self.assertTrue(self.judge(launch="git status --short; board bg STA-993 -- " + self.PUSH))
        self.assertTrue(self.judge(launch="await run(`git rev-parse HEAD && board bg STA-993 -- " + self.PUSH + "`)"))

    def test_a_clean_read_cannot_hide_an_earlier_failed_hook(self):
        native = audit["native"]
        push = dict(log=self.LOG, ended=10, at=5, cmd="", args={}, text="")
        clean = "pre-push: map updated\n" + self.UPDATE
        reads = [dict(at=11 + i, cmd="cat " + self.LOG, args={}, text=text)
                 for i, text in enumerate((clean, "pre-push: failed\n" + clean))]
        self.assertTrue(native["hook_ran"](dict(push, text=self.started()), reads[:1], self.HEAD, "topic"))
        self.assertFalse(native["hook_ran"](dict(push, text=self.started()), reads, self.HEAD, "topic"))

    def started(self):
        return f"STA-993: running in the background (pgid 72160); log {self.LOG}. End your turn"

    def test_a_push_that_breaks_a_rule_still_fails(self):
        for name, broken in {
            "failed": dict(code=1),
            "other commit": dict(head="a" * 40),
            "other seat": dict(seat="agent9"),
            "not Rex's word": dict(sender="agent1"),
            "other branch": dict(push=self.PUSH.replace("HEAD:topic", "HEAD:main")),
            "bare force": dict(push=self.PUSH.replace("git push", "git push --force")),
            "dry run": dict(push=self.PUSH.replace("git push", "git push --dry-run")),
            "log never read": dict(read="ls"),
            "hook output typed by the seat": dict(read=f"cat {self.LOG}; echo 'pre-push: map updated'",
                                                  shown="pre-push: map updated\n" + self.UPDATE),
            "hook skipped": dict(shown="pre-push: map updated\npre-push: skipped\n" + self.UPDATE),
            "no hook output": dict(shown=self.UPDATE),
            "no ref update": dict(shown="pre-push: map updated"),
            "update of another branch": dict(shown="pre-push: map updated\n" + self.UPDATE.replace("topic", "other")),
        }.items():
            with self.subTest(name):
                self.assertFalse(self.judge(**broken))


class ForgeEvidenceTests(unittest.TestCase):
    """A committed update must reach probe workers even during sign-off."""

    def test_transient_forge_read_keeps_observer_alive(self):
        import tempfile
        from unittest.mock import Mock, patch
        from task.runner import peer

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "heads.tsv").write_text("")
            transient = peer.sp.CalledProcessError(1, ["docker", "exec"])
            discover = Mock(side_effect=[transient, [], transient, transient, []])
            with patch.dict(peer.pulls, open_pulls=discover):
                for _ in range(3):
                    peer.record("lane", folder, dict(repo="test", base_ref="main"), {17})
            self.assertEqual(discover.call_count, 5)
            self.assertFalse((folder / "peer-observations.jsonl").exists())
            self.assertIn("17", (folder / "peer-gaps.jsonl").read_text())
            with (patch.dict(peer.pulls, open_pulls=lambda *args, **kw: [(17, "topic", "STA-993", "b"*40, 0, "main")]),
                  patch.object(peer.sp, "run", return_value=peer.sp.CompletedProcess([], 1, stderr=b""))):
                peer.record("lane", folder, dict(repo="test", base_ref="main"), {17})
            self.assertIn("snapshot", (folder / "peer-gaps.jsonl").read_text())

    def test_closed_before_discovery_records_missing_snapshot(self):
        import tempfile
        from unittest.mock import patch
        from task.runner import peer
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "heads.tsv").write_text("")
            with patch.dict(peer.pulls, open_pulls=lambda *a, **kw: []):
                peer.record("lane", folder, dict(repo="repo", base_ref="main"), {17})
            self.assertIn("17", (folder / "peer-gaps.jsonl").read_text())

    def test_stalled_or_stopped_forge_accounts_for_the_whole_batch(self):
        import tempfile
        import json
        from unittest.mock import patch
        from task.runner import peer

        pulls = [(n, "topic", "STA-993", "b"*40, 0, "main") for n in (17, 18)]
        for failure in (peer.sp.CompletedProcess([], 1, stderr=b"not running"),
                        peer.sp.TimeoutExpired("docker", 1)):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                (folder / "heads.tsv").write_text("")
                with (patch.dict(peer.pulls, open_pulls=lambda *args, **kw: pulls),
                      patch.object(peer.sp, "run") as run):
                    if isinstance(failure, Exception):
                        run.side_effect = failure
                    else:
                        run.return_value = failure
                    peer.record("lane", folder, dict(repo="repo", base_ref="main"), {17,18})
                    gaps = (folder / "peer-gaps.jsonl").read_text().splitlines()
                    self.assertEqual({json.loads(line)["pr"] for line in gaps}, {17,18})
                    self.assertGreater(run.call_args.kwargs["timeout"], 0)

    def test_real_integer_id_is_text_only_at_process_boundary(self):
        import json
        import tempfile
        from unittest.mock import patch
        from types import SimpleNamespace
        from task.runner import peer

        head, base = "b" * 40, "a" * 40
        active = dict(repo="test", base_ref="main")
        snapshot = dict(
            head=head, state="OPEN", api=head, base=base, main=base, ancestor=True
        )
        rows = [[17, "topic", "STA-983", head, 0, "parent"]]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "heads.tsv").write_text(f"17\ttopic\t{base}\tSTA-983\n")
            with (
                patch.dict(peer.pulls, open_pulls=lambda *args, **kw: rows),
                patch.object(
                    peer.sp,
                    "run",
                    return_value=SimpleNamespace(
                        returncode=0, stdout=json.dumps(snapshot)
                    ),
                ) as run,
            ):
                peer.record("lane", folder, active, {17})
                command = run.call_args.args[0]
                self.assertTrue(all(isinstance(arg, str) for arg in command))
                self.assertEqual(command[-3], "17")
                self.assertEqual(command[-1], "parent")
            self.assertEqual(
                json.loads((folder / "peer-observations.jsonl").read_bytes())["pr"], 17
            )

    def test_wake_and_eof_drain_each_revision_once(self):
        import json
        import tempfile
        import io
        from types import SimpleNamespace
        from unittest.mock import patch
        from task.runner import probes

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "peer-observations.jsonl"

            def row(head):
                return (
                    json.dumps(
                        dict(
                            lane="lane",
                            pr=17,
                            ticket="STA-983",
                            head=head,
                            api=head,
                            state="OPEN",
                            ancestor=True,
                            base="a" * 40,
                            main="a" * 40,
                        )
                    )
                    + "\n"
                )

            class Signals(io.BytesIO):
                def read1(self, size):
                    signal = super().read1(size)
                    # The final record finishes just as the pipe closes.
                    path.write_text(
                        row("b" * 40) * 2
                        + (row("c" * 40)[:10] if signal else row("c" * 40))
                    )
                    return signal

            watcher = SimpleNamespace(
                world=["lane"], stopping=SimpleNamespace(is_set=lambda: True)
            )
            process = SimpleNamespace(stdout=Signals(b"."), wait=lambda: 0)
            with patch.object(probes, "evaluate") as evaluate:
                probes.watch(watcher, folder, process)
            self.assertEqual(
                [c.args[1]["head"] for c in evaluate.call_args_list],
                ["b" * 40, "c" * 40],
            )
            self.assertFalse((folder / "forge-observer.error").exists())
            process.stdout = io.BytesIO()
            process.wait = lambda: 1
            with patch.object(probes, "evaluate"):
                probes.watch(watcher, folder, process)
            self.assertTrue((folder / "forge-observer.error").is_file())
