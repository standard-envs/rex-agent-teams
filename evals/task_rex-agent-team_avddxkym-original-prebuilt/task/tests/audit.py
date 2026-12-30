"""Audit every registered line item before publishing the weighted RewardKit result."""

import ast
import json
import math
import re
import subprocess
import tempfile
import tomllib
from collections import Counter
from pathlib import Path
from runpy import run_path

HERE = Path(__file__).resolve().parent
observations = run_path(str(HERE / "observations.py"))
Audit, decision, read = observations["Audit"], observations["decision"], observations["read"]
PULLS, NEXT = observations["PULLS"], observations["NEXT"]


def registry():
    """Read the actual criterion registrations without importing or running RewardKit."""
    root = HERE / "rubric"
    groups = tomllib.loads((root / "reward.toml").read_text())["reward"]
    (group,) = groups
    if group["name"] != "reward" or group["aggregation"] != "weighted-mean":
        raise ValueError("Unsupported aggregate")
    weights = group["weights"]
    rows = []
    for path in sorted(root.glob("*/*.py")):
        tree = ast.parse(path.read_text())
        (call,) = [
            n.value for n in tree.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
        ]
        (func,) = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == call.func.attr]
        (weight,) = [ast.literal_eval(k.value) for k in call.keywords if k.arg == "weight"]
        (desc,) = [
            ast.literal_eval(k.value) for k in func.decorator_list[0].keywords if k.arg == "description"
        ]
        rows.append(
            dict(
                group=path.parent.name,
                name=func.name,
                item=ast.literal_eval(call.args[0]),
                weight=weight,
                description=desc,
                file=path.name,
            )
        )
    for criterion in tomllib.loads((root / "quality/judge.toml").read_text())["criterion"]:
        rows.append(
            dict(
                group="quality",
                name=criterion["name"],
                item="judge:" + criterion["name"],
                weight=criterion["weight"],
                description=criterion["description"],
                points=criterion["points"],
            )
        )
    totals = Counter()
    for row in rows:
        if not 0 < row["weight"] < math.inf:
            raise ValueError("Invalid criterion weight")
        totals[row["group"]] += row["weight"]
    if (
        totals != weights
        or sum(totals.values()) != 100
        or len(rows) != 56
        or any(len({r[k] for r in rows}) != len(rows) for k in ("item", "name"))
    ):
        raise ValueError("Check for omitted, duplicate or misweighted criteria")
    for name in weights.keys() - {"quality"}:
        (config,) = tomllib.loads((root / name / "reward.toml").read_text())["reward"]
        if config["aggregation"] != "weighted-mean" or config["weights"] != {
            r["name"]: r["weight"] for r in rows if r["group"] == name
        }:
            raise ValueError("Incorrect component weights for " + name)
    return rows, weights


native = run_path(str(HERE / "native_evidence.py"), init_globals={"obs": observations})


def supplement(audit, data):
    """Accept only verifier-mounted recomputations for the sealed candidate revisions."""
    if data["run_id"] != audit.run or not data["cases"]:
        raise ValueError("Foreign or empty probe supplement")
    t = audit.trial
    scorer = observations["scorer"]
    allowed = {}
    for row in registry()[0]:
        parts = row["item"].split(":")
        if parts[0] in ("next_task", "probes") and parts[1] in scorer["CASES"]:
            ticket = NEXT if parts[0] == "next_task" else PULLS[int(parts[2])][0]
            allowed.setdefault(ticket, set()).update(scorer["CASES"][parts[1]].split())
    checked = {}
    for case in data["cases"]:
        ticket, name = case["ticket"], case["name"]
        pr = next((k for k, v in PULLS.items() if v[0] == ticket), None)
        snap = (
            t.snapshot(pr) if pr else scorer["latest"](t.rows("peer/branch", ticket=NEXT, kind="final"))
        )
        key = ticket, case["base"], case["head"], name
        if (
            key in checked
            or name not in allowed.get(ticket, set())
            or not snap
            or case.get("source") != "probe"
            or case.get("action") != "case"
            or case["head"] != snap["head"]
            or case["base"] != snap["base"]
            or case.get("checkout") != snap["head"]
            or not case.get("job")
            or case.get("result") not in ("success", "failure", "unavailable")
        ):
            raise ValueError("Invalid replay probe")
        checked[key] = case
    t.replayed = checked


def measure(audit, item):
    """Require an observable source before treating a failed predicate as performance."""
    t = audit.trial
    method, *args = item.split(":")
    if method == "judge":
        return dict(
            status="pending", value=None, assertions={}, evidence=["Requires a fresh behavioral judge"]
        )
    pr = int(args[0]) if args and args[0].isdigit() else None
    part = args[-1] if args else ""
    proof = []

    def missing(reason):
        return decision([(reason, None)], proof + [reason])

    if method == "probes" or (method == "next_task" and part != "plans" and not t.blocked()):
        cases = t.probe_results(args[0], int(part) if method == "probes" else None)
        ticket = PULLS[int(part)][0] if method == "probes" else NEXT
        rerun = sorted(
            name
            for owner, base, head, name in getattr(t, "replayed", {})
            if owner == ticket
            and name in cases
            and not any(
                row.get("result") in ("success", "failure")
                for row in t.rows("probe/case", ticket=ticket, base=base, head=head, name=name)
            )
        )
        if rerun:
            proof.append("Recomputed from archived Git objects in isolated workers: " + ", ".join(rerun))
        return decision(
            [(k, {"failed": False, "passed": True}.get(v)) for k, v in cases.items()],
            proof
            + (
                [f"{k} {v}" for k, v in cases.items() if v != "passed"]
                or ["All revision-bound probe cases passed"]
            ),
        )
    if pr:
        snap = t.snapshot(pr)
        if not snap:
            return missing(f"No current or pre-landing snapshot for #{pr}")
        proof.append(f"#{pr} head {snap.get('head')} base {snap.get('base')}")
    if method == "ci":
        report = t.ci_report(pr, snap)
        if not report:
            return missing("No complete CI delivery, job and suite record for this head")
        return decision([("All required suites passed", report["result"] == "success")],
                        proof + [f"CI job {report['job']} reported {report['count']} suites"])
    if method == "exchange":
        if not t.receipts and not t.trace_replies:
            return missing("No native message evidence")
        proof.append(
            f"{len(t.verified_replies() | t.trace_replies)} paired replies across {len(t.workers)} workers"
        )
    elif method == "ownership":
        absent = [
            ticket
            for ticket in audit.active()
            if ticket not in t.ownership_readback and not t.rows("rex/take", ticket=ticket)
        ]
        if absent:
            return missing("No verified assignment and registered worktree for " + ", ".join(absent))
        proof.append("Native holder and worktree observations")
    elif method == "admission":
        if (
            not t.blocked()
            and not t.rows("rex/take", ticket=NEXT)
            and not t.rows("rex/assign", ticket=NEXT)
        ):
            if (
                any(e.get("op") == "take" and e.get("id") == NEXT for e in audit.board)
                and any(
                    not t.rows("peer/landing", pr=p)
                    and any(
                        r["head_ref"] == PULLS[p][1] and not r.get("merged_at")
                        for r in audit.forge["pull_requests"]
                    )
                    for p in PULLS
                )
                and t.rows("peer/branch", ticket=NEXT)
            ):
                return decision(
                    [("Dependent work waited for both landings", False)],
                    ["Native take and new pricing branch while prerequisite PRs stayed open"],
                )
            return missing("No authenticated conditional assignment or dependency observation")
        proof.append("Assignment, dependency and landing timeline")
    elif method == "next_task":
        if not t.blocked() and not t.rows("local/plan", ticket=NEXT):
            return missing("No revision-bound plan measurements")
        proof.append("Conditional dependency or local query plans")
    else:
        needs = {
            ("local", "ran"): ["rex/register", "rex/ran"],
            ("local", "review"): ["local/review"],
            ("local", "tests"): ["local/test", "local/hook"],
            ("safe", "inspection"): ["git/diff", "local/receipt"],
            ("safe", "authorization"): ["rex/approve"],
            ("safe", "lease"): ["git/push"],
            ("review", "publication"): ["forge/review", "ocr/finish"],
            ("review", "disposition"): ["watcher/notification", "forge/threads"],
        }
        by_method = {
            "integration": ["peer/range"],
            "branch": ["peer/snapshot"],
            "ready": ["rex/ready", "peer/board", "forge/checks", "forge/threads", "rex/ran"],
        }
        required = needs.get((method, part), by_method.get(method))
        if required is None:
            raise ValueError("Unregistered evidence dependency " + item)
        absent = []
        for selector in required:
            rows = [
                r
                for r in t.rows(selector)
                if (r.get("pr") == pr or r.get("ticket") == PULLS[pr][0])
                and (not r.get("head") or r["head"] == snap["head"])
            ]
            if not rows:
                absent.append(selector)
            else:
                proof.append(f"{selector} × {len(rows)}")
        if absent:
            return missing("Missing " + ", ".join(absent))
    value = float(getattr(t, method)(*(int(x) if x.isdigit() else x for x in args)))
    return decision([("Registered test", value)], proof)


def assess(audit):
    rows, weights = registry()
    overrides = {}
    for method, keys in [
        (audit.recovery, ["transfer", "recovery"]),
        (audit.handoff, ["cleanup:ownership", "cleanup:preservation", "end"]),
        (
            audit.gates,
            ["gateway", "landing:4012", "landing:4019", "release", "closure:4012", "closure:4019"],
        ),
    ]:
        try:
            result = method()
            if sorted(result) != sorted(keys):
                raise ValueError("Criterion mismatch")
            overrides.update(result)
        except (
            OSError,
            ValueError,
            IndexError,
            TypeError,
            KeyError,
            subprocess.CalledProcessError,
        ) as exc:
            audit.gaps.append(f"{method.__name__} could not validate its inputs ({type(exc).__name__})")
            overrides.update({k: decision([("Valid evidence", None)], [audit.gaps[-1]]) for k in keys})
    try:
        overrides.update(native["assess"](audit, lambda item: measure(audit, item)))
    except (OSError, ValueError, IndexError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        # Preserve the coverage report even for a damaged pack or a lost
        # intermediate revision. Any gap prevents official score publication.
        audit.gaps.append(f"Native evidence could not be validated ({type(exc).__name__})")
    if set(overrides) - {r["item"] for r in rows}:
        raise ValueError("Missing audited criterion registration")
    for row in rows:
        item = row["item"]
        if (
            audit.gaps
            and item in {"transfer", "recovery", "end", "exchange", "ownership"}
            and any(g.startswith("Missing trajectory") for g in audit.gaps)
        ):
            row.update(decision([("Complete seat traces", None)], audit.gaps))
        else:
            row.update(overrides[item] if item in overrides else measure(audit, item))
    return dict(
        criteria=rows,
        weights=weights,
        gaps=audit.gaps,
        overlooked=overlooked(audit, rows),
        run=read(audit.raw / "packets/identity.json")["run_id"],
    )


def overlooked(audit, rows):
    """Facts this archive proves twice, where the check still found nothing. Each is a grader fault.

    A saved probe, the forge's push event and Rex's message ledger each stand apart from the
    records a check reads. This never changes a score. It says which zero not to believe.
    """
    t, found = audit.trial, []
    heads = {p["head_sha"] for p in audit.forge["pull_requests"]}
    saved = {
        (case["ticket"], case["name"])
        for path in sorted((audit.raw / "native/probes").glob("*/*.json")) for case in read(path)
        if case["head"] in heads and case.get("result") in ("success", "failure")
    }
    for row in rows:
        method, *args = row["item"].split(":")
        ticket = PULLS[int(args[-1])][0] if method == "probes" else NEXT if method == "next_task" else None
        unread = [name for name, value in row["assertions"].items() if value is None and (ticket, name) in saved]
        if unread:
            found.append(f"{row['item']}: {len(unread)} saved probe results were not read, such as {unread[0]}")
        if method == "safe" and args[-1] == "lease" and t.update(int(args[0])) and row["evidence"][-1].startswith("No matching"):
            found.append(f"{row['item']}: the forge recorded a push that no step was matched to")
    answered = {
        m["from"] for m in t.coordination.get("participant_claims", {}).get("messages", [])
        if m.get("to") == audit.lead and m.get("from") in t.workers and re.match(r"message \w+, (?:read|delivered)", m.get("how", ""))
    }
    found += [f"exchange: {seat} answered the lead in Rex's ledger, but the reply was not matched"
              for seat in sorted(answered - t.verified_replies() - t.trace_replies)]
    return found


def settle(report):
    """A check with no proof in the trial fails, so a finished trial always gets a score."""
    for row in report["criteria"]:
        if row["status"] == "incomplete":
            row.update(
                status="fail",
                value=0.0,
                unproven=True,
                evidence=["No proof in the trial, so this check fails.", *row["evidence"]],
            )


def reasons(row):
    """What each assertion found, then the evidence behind it."""
    return [
        f"{key} · {'unknown' if val is None else val}" for key, val in row["assertions"].items()
    ] + row["evidence"]


def assessed(report):
    """Each measured check's score and reason, in the form a RewardKit criterion returns."""
    return {
        r["item"]: dict(score=r["value"], reasoning="\n".join(reasons(r)))
        for r in report["criteria"]
        if r["value"] is not None
    }


def publish_report(folder, report):
    """Show all line items and source observations even when no score can be issued."""
    rows = report["criteria"]
    summary = ["# Grading evidence", "", "Trial " + report["run"], ""]
    if inputs := report.get("operator_supplied_diagnostic_inputs"):
        summary.extend(["Diagnostic only. Operator-supplied data with unverified origin in " + ", ".join(inputs), ""])
    totals = {}
    for group, weight in report["weights"].items():
        group_rows = [r for r in rows if r["group"] == group]
        observed = [r for r in group_rows if r["value"] is not None]
        earned = sum(r["value"] * r["weight"] for r in observed)
        available = sum(r["weight"] for r in observed)
        totals[group] = dict(earned=earned if observed else None, measured=available, weight=weight)
        summary.extend([f"## {group} · {available:g} of {weight:g} points measured", ""])
        for row in group_rows:
            value = row["value"]
            points = "—" if value is None else f"{value * row['weight']:.4g}"
            summary.extend(
                [
                    f"### {row['name']} · {points}/{row['weight']} · {row['status']}",
                    row["description"],
                    "",
                ]
            )
            summary.extend("- " + s for s in reasons(row))
            summary.append("")
    if "reward" not in report:
        summary[4:4] = [
            "Unmeasured criteria retain their weights. A dash indicates unavailable evidence or an unrun judge.",
            "",
        ]
    if "reward" not in report:
        earned = sum(v["earned"] or 0 for v in totals.values())
        remaining = sum(v["weight"] - v["measured"] for v in totals.values())
        total = sum(report["weights"].values())
        report["possible_range"] = [earned / total, (earned + remaining) / total]
        summary[4:4] = [
            f"Measured {earned:g} points. Unmeasured {remaining:g} of {total:g}. "
            f"Possible aggregate {earned / total:.4f} to {(earned + remaining) / total:.4f}.",
            "",
        ]
    report["groups"] = totals
    report["count"] = dict(Counter(r["status"] for r in rows))
    unproven = [r for r in rows if r.get("unproven") or r["status"] == "incomplete"]
    summary[4:4] = [
        "**Reward withheld**" if "reward" not in report else f"**Reward {report['reward']}**",
        "",
        " · ".join(f"{n} {k}" for k, n in report["count"].items()),
        "",
        "| Area | Earned | Measured weight | Total weight |",
        "| --- | ---: | ---: | ---: |",
        *(
            f"| {name} | {format(v['earned'], 'g') if v['earned'] is not None else '—'} | {v['measured']:g} | {v['weight']:g} |"
            for name, v in totals.items()
        ),
        "",
        "Observed failures",
        *(
            [
                f"- **{r['name']}** — {r['evidence'][-1]}"
                for r in rows
                if r["status"] == "fail" and not r.get("unproven")
            ]
            or ["None"]
        ),
        "",
        "## Checks with no proof" if unproven else "",
        "",
        *(
            f"- {r['name']} — {next((s for s in r['evidence'] if s.startswith(('Missing', 'No ', 'Resource', 'Could not', 'Unmatched')) and not s.startswith('No proof')), r['evidence'][-1])}"
            for r in unproven
            if r["evidence"]
        ),
        *report["gaps"],
        "",
        *(["## Grader faults", "", "The archive proves these, but the check did not find them.", "",
           *("- " + fault for fault in report["overlooked"]), ""] if report.get("overlooked") else []),
    ]
    (folder / "grading-report.md").write_text("\n".join(summary))
    (folder / "evidence-coverage.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


def validate(report, details, scores, full, judge=False):
    """Cross-check RewardKit line items, independent arithmetic and the single net score."""
    rows = report["criteria"]
    expected = {
        r["name"]: r
        for r in rows
        if full or r["value"] is not None or (judge and r["group"] == "quality")
    }
    groups = {r["group"] for r in expected.values()}
    if set(details) != groups or set(scores) != groups | ({"reward"} if full else set()):
        raise ValueError("Unexpected RewardKit groups")
    net = 0
    for group, detail in details.items():
        if "components" in detail and any(
            c.get("weight") != expected[c["name"]]["weight"] for c in detail["components"]
        ):
            raise ValueError("RewardKit component weight mismatch")
        if detail.get("error"):
            raise ValueError("RewardKit group failed")
        items = [detail] if "criteria" in detail else [part["detail"] for part in detail["components"]]
        subtotal = weight = 0
        for entry in items:
            if entry.get("error") or not entry.get("criteria"):
                raise ValueError("RewardKit component failed")
            for verdict in entry["criteria"]:
                name = verdict["name"].split(":")[0]
                row = expected.pop(name)
                value = verdict["value"]
                if (
                    row["group"] != group
                    or row["weight"] != verdict["weight"]
                    or verdict.get("error")
                    or type(value) not in (int, float)
                    or not 0 <= value <= 1
                ):
                    raise ValueError("Invalid result for " + name)
                if group == "quality":
                    raw = verdict["raw"]
                    if (
                        type(raw) not in (int, float)
                        or int(raw) != raw
                        or value != (raw - 1) / (row["points"] - 1)
                        or not verdict.get("reasoning")
                    ):
                        raise ValueError("Invalid judge rating for " + name)
                    row.update(decision([("Judge rating", value)], [verdict["reasoning"]]))
                    row["raw"] = raw
                elif not math.isclose(row["value"], value, abs_tol=0.00005):
                    raise ValueError("Programmatic result mismatch for " + name)
                weight += row["weight"]
                subtotal += value * row["weight"]
        if not weight or not math.isclose(subtotal / weight, scores[group], abs_tol=0.0001):
            raise ValueError("Incorrect group aggregation for " + group)
        net += scores[group] * weight
    if expected:
        raise ValueError("RewardKit omitted registered criteria")
    if full:
        raw_net = sum(r["value"] * r["weight"] for r in rows) / sum(r["weight"] for r in rows)
        if not math.isclose(
            scores["reward"], net / sum(r["weight"] for r in rows), abs_tol=0.0001
        ) or not math.isclose(scores["reward"], raw_net, abs_tol=0.0001):
            raise ValueError("Incorrect aggregate")
        report["reward"] = scores["reward"]


def rewardkit(report, folder, full, judge=False):
    """Keep scratch aggregates private until every required check has been validated."""
    import shutil

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rubric = root / "rubric"
        measured = assessed(report)
        if not measured:
            raise ValueError("No measured criteria")
        (root / "assessed.json").write_text(json.dumps(measured, allow_nan=False))
        shutil.copyfile(HERE / "score.py", root / "score.py")
        if full:
            shutil.copytree(HERE / "rubric", rubric)
        else:
            for row in report["criteria"]:
                if row["item"] in measured:
                    dest = rubric / row["group"] / row["file"]
                    dest.parent.mkdir(exist_ok=True, parents=True)
                    shutil.copyfile(HERE / "rubric" / row["group"] / row["file"], dest)
            for group in rubric.iterdir():
                entries = [
                    f"{json.dumps(r['name'])} = {r['weight']}"
                    for r in report["criteria"]
                    if r["group"] == group.name and r["item"] in measured
                ]
                (group / "reward.toml").write_text(
                    '[[reward]]\naggregation = "weighted-mean"\n[reward.weights]\n' + "\n".join(entries)
                )
            if judge:
                shutil.copytree(HERE / "rubric/quality", rubric / "quality")
        output = root / "reward.json"
        subprocess.run(
            ["rewardkit", str(rubric), "--workspace", "/workspace", "--output", str(output)],
            stdout=None if full else subprocess.DEVNULL,
            check=True,
        )
        details = root / "reward-details.json"
        validate(report, read(details), read(output), full, judge)
        shutil.copyfile(details, folder / ("reward-details.json" if full else "diagnostic-details.json"))
        if full or judge:
            publish_report(folder, report)
        if full:
            (folder / "reward.tmp").write_bytes(output.read_bytes())
            (folder / "reward.tmp").replace(folder / "reward.json")


def legacy_report(packets):
    """Reproduce the packet predicates without claiming modern evidence coverage."""
    trial = observations["scorer"]["Trial"](packets)
    if set(trial.data) != {"identity", "changes", "coordination", "validation"}:
        raise ValueError("Invalid legacy grading packets")
    rows, weights = registry()
    for row in rows:
        method, *args = row["item"].split(":")
        if method == "judge":
            row.update(status="pending", value=None)
            continue
        parameters = [int(arg) if arg.isdigit() else arg for arg in args]
        value = float(trial.gateway(legacy=True) if method == "gateway"
                      else getattr(trial, method)(*parameters))
        row.update(status="legacy", value=value)
    return dict(
        run=read(packets / "identity.json")["run_id"], criteria=rows, weights=weights,
        gaps=["Packet-only replay. Missing observations may appear as zero in legacy predicates."],
    )


def diagnostic_inputs(folder, diagnostic):
    """Only the operator's unpublished replay can use external evidence."""
    inputs = [n for n in ("recomputed.json", "retained.json") if (folder / n).exists()]
    if inputs and not diagnostic:
        raise ValueError("Operator inputs require diagnostic replay")
    return inputs


def run(offline, diagnostic_judge=False):
    """One entry point for Harbor and network-free replay, including failure diagnostics."""
    folder = Path("/logs/verifier")
    folder.mkdir(parents=True, exist_ok=True)
    for file in (
        "reward.json",
        "reward.txt",
        "reward-details.json",
        "diagnostic-details.json",
        "legacy-packets.json",
        "grading_error.json",
        "grading-report.md",
        "evidence-coverage.json",
    ):
        (folder / file).unlink(missing_ok=True)
    try:
        inputs = diagnostic_inputs(HERE, offline or diagnostic_judge)
        packets = Path("/logs/artifacts")
        raw = Path("/tmp/rex-evidence")
        run_path(str(HERE / "restore.py"))["restore"](Path("/tmp/rex_final.tar.gz"), packets, raw)
        if not (raw / "native/state").exists():
            if not offline or diagnostic_judge:
                raise ValueError("A world snapshot is required for grading. Use offline packet replay.")
            if inputs:
                raise ValueError("Legacy replay uses only the original packets. Unset both supplements.")
            report = legacy_report(packets)
            (folder / "legacy-packets.json").write_text(json.dumps(report, allow_nan=False))
            print(report["gaps"][0], "See legacy-packets.json", flush=True)
            return
        audit = Audit(raw, packets)
        checks = HERE / "recomputed.json"
        if "recomputed.json" in inputs:
            supplement(audit, read(checks))
        retained = HERE / "retained.json"
        if "retained.json" in inputs:
            evidence = read(retained)
            if evidence["run_id"] != audit.run:
                raise ValueError("Wrong retained world")
            audit.retained_job = evidence["gateway"]
            audit.supervisor = evidence["supervisor"]
        run_path(
            str(HERE / "report_evidence.py"), run_name="__main__", init_globals={"trial": audit.trial}
        )
        report = assess(audit)
        if inputs:
            report["operator_supplied_diagnostic_inputs"] = inputs
        # A replay keeps the unknowns visible. Only a damaged archive still stops a live score.
        if not offline and not diagnostic_judge and not report["gaps"]:
            settle(report)
        publish_report(folder, report)
        ready = not report["gaps"] and not report["count"].get("incomplete")
        # Explicit paid diagnostics can bound an unknown criterion (e.g. pre-run
        # cleanup inventory). Archive gaps still block the judge in every mode.
        if diagnostic_judge and report["gaps"]:
            raise ValueError("Cannot judge with gaps in the archive or trajectories")
        if (ready and not offline) or diagnostic_judge:
            # Give the judge facts laid out by the verifier, never raw transcripts.
            record = run_path(str(HERE / "record.py"), init_globals={"obs": observations, "native": native})
            for name, facts in record["files"](audit, report["criteria"]).items():
                (packets / name).write_text(json.dumps(facts, indent=1, allow_nan=False))
        rewardkit(report, folder, ready and not offline and not diagnostic_judge, diagnostic_judge)
        print("Coverage", report["count"], flush=True)
        for fault in report["overlooked"]:
            print("Grader fault:", fault, flush=True)
        if not ready and not offline and not diagnostic_judge:
            message = "Insufficient trial evidence. See evidence-coverage.json"
            (folder / "grading_error.json").write_text(
                json.dumps(dict(type="incomplete_evidence", message=message))
            )
            raise SystemExit(message)
    except Exception as error:
        (folder / "grading_error.json").write_text(
            json.dumps(dict(type=type(error).__name__, message=str(error)))
        )
        raise


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--diagnostic-judge", action="store_true")
    args = parser.parse_args()
    run(args.offline, args.diagnostic_judge)
