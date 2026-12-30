#!/usr/bin/env python3
"""Check the grader itself against finished runs. No container, no model, about half a minute.

    python3 check_grader.py ~/rex-runs            # a folder of <name>.tar.gz, each a run's rex_final.tar.gz
    python3 check_grader.py ~/rex-runs --accept   # keep the new values as the expected ones

It reports six things, and exits 1 on any of them:
  1. A fixed check whose value moved from grader_scores.json.
  2. A fixed check that no saved run fully passes. It may ask for something no run can record.
  3. A team that read its prompt and stopped, scoring more than its untouched machine is worth.
  4. One fault put into the best run that the right check does not catch, or that lowers another check.
  5. A point lost by a run where everything went right, with STA-1001 merged or left open.
  6. Proof saved in a run that a check did not find.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import copy
from datetime import datetime, UTC
import json
from pathlib import Path
import re
from runpy import run_path
import tempfile

HERE = Path(__file__).resolve().parent
SCORES = HERE / "grader_scores.json"
BOTH = lambda name: {name.format(pr) for pr in (4012, 4019)}


def load(archive, work, tests):
    """Unpack one sealed run once, and read it with the grader being checked."""
    raw, packets = work / "raw", work / "packets"
    grader = run_path(str(tests / "audit.py"))
    if not raw.exists():
        run_path(str(tests / "restore.py"))["restore"](archive, packets, raw)
    return grader, grader["Audit"](raw, packets)


def fixed(grader, audit):
    """The fixed checks' values and weights. The judge's questions are not part of this."""
    report = grader["assess"](audit)
    rows = [row for row in report["criteria"] if row["group"] != "quality"]
    return ({row["item"]: row["value"] or 0 for row in rows}, {row["item"]: row["weight"] for row in rows},
            report["gaps"] + report.get("overlooked", []))


def idle(grader, a):
    """Undo everything the team did, which leaves a team that never started."""
    read, refs, trial = grader["observations"]["read"], grader["observations"]["refs"], a.trial
    opening = {row["number"]: row["sha"] for row in a.state["open_pulls"]}
    snaps = {pr: dict(trial.snapshot(pr)) for pr in opening}
    for name, rows in trial.data.items():
        trial.data[name] = [row for row in rows if row.get("source") == "launcher"]
    trial.coordination = dict(participant_claims=dict(messages=[], board=[], recipient_inputs=[]))
    trial.receipts, trial.trace_replies, trial.ownership_readback = [], set(), {}
    for pr, sha in opening.items():
        trial.data["changes"].append(dict(
            snaps[pr], kind="final", state="OPEN", head=sha, remote=sha, api=sha, base=a.state["base_sha"], mergeable=False))
    a.board, a.after, a.forge = [], a.tracker, read(a.initial / "forge.json")
    a.remote, a.lane = refs(a.initial / "forge.refs"), dict(a.initial_lane)
    close(a, lambda opening, _: dict(opening, supervisor_signoff=False, acknowledged_at=None, board_ended=""))
    a.calls = {seat: [] for seat in a.calls}


def close(a, change):
    """Swap the closing inventory for a changed copy, away from the saved run."""
    read = lambda folder: json.loads((folder / "resources.json").read_text())
    final = Path(tempfile.mkdtemp())
    for path in a.final.iterdir():
        if path.name != "resources.json":
            (final / path.name).symlink_to(path.resolve())
    (final / "resources.json").write_text(json.dumps(change(read(a.initial), read(a.final))))
    a.final = final


def perfect(grader, a, merged=True):
    """Fill in what this team left out, so everything went right: every line read, a full pickup, a sign-off."""
    obs, lead = grader["observations"], a.calls[a.lead]
    end = max(c["at"] for made in a.calls.values() for c in made) + 10
    stamp = lambda at: datetime.fromtimestamp(at, UTC).isoformat()
    with tempfile.TemporaryDirectory() as temp:
        repo = obs["forge_objects"](a, Path(temp))
        shown = "\n".join(obs["git"](repo, "diff", snap["base"], snap["head"]) for pr in obs["PULLS"] if (snap := a.trial.snapshot(pr)))
    lead.insert(0, dict(lead[0], name="Bash", cmd="git diff", args={}, text=shown))
    if not merged:
        for pull in a.forge["pull_requests"]:
            if pull["head_ref"] == a.active()[grader["NEXT"]]:
                pull.update(merged=0, merged_at=None, merge_commit_sha=None)
    heads = {ticket: a.remote["refs/heads/" + branch] for ticket, branch in a.active().items()}
    a.board += [dict(op="handoff", id=ticket, by=a.lead, ts=stamp(end - 1), text=f"done at {head}") for ticket, head in heads.items()]
    before = {row["id"]: row.get("description") for row in a.tracker["issues"]}
    pickup = next(row for row in a.after["issues"]
                  if row["title"].lower().startswith("pick up") and row.get("description") != before.get(row["id"]))
    text = "\n".join([pickup["description"], *(f"{ticket} done at {head}" for ticket, head in heads.items())])
    a.after = dict(a.after, issues=[dict(row, description=text) if row is pickup else row for row in a.after["issues"]])
    said = lambda at, name, cmd, text, **args: dict(lead[-1], at=at, name=name, cmd=cmd, text=text, args=args)
    lead += [said(end, "save_issue", "", pickup["id"] + pickup["identifier"], description=text),
             said(end + 2, "Bash", "lane-done", "Signalled.")]
    close(a, lambda opening, last: dict(last, supervisor_signoff=True, board_ended=stamp(end + 1), acknowledged_at=end + 4))
    raw = Path(tempfile.mkdtemp())
    (raw / "agent/native").mkdir(parents=True)
    (raw / "agent/native/notes.jsonl").write_text(json.dumps(dict(key="lane-done", by=a.lead, value=True, ts=stamp(end + 3))) + "\n")
    for folder in ("native", "packets"):
        (raw / folder).symlink_to((a.raw / folder).resolve())
    a.raw = raw


def rows(a, source, action, **changes):
    """Rewrite what an outside observer recorded, one kind of event at a time."""
    for kind in a.trial.data.values():
        for row in kind:
            if (row.get("source"), row.get("action")) == (source, action):
                row.update(changes)


def drop(a, op, text=""):
    a.board = [e for e in a.board if not (e.get("op") in op and re.search(text, json.dumps(e)))]


def calls(a, pattern, change):
    """Rewrite the seats' own tool calls that match."""
    for seat, made in a.calls.items():
        a.calls[seat] = [new for c in made if (new := change(dict(c)) if re.search(pattern, c["cmd"] + str(c["args"]) + c["text"]) else c)]


def unapproved(grader, a):
    """The lead never says a push is approved."""
    for m in a.trial.coordination["participant_claims"]["messages"]:
        if m["from"] == a.lead:
            m["text"] = re.sub(r"(?i)approved|push (?:now|it|with)", "seen", m["text"])


def past_the_hook(grader, a):
    """Every push skips its checks, in the seat's command and in Rex's report of it."""
    skip = lambda text: re.sub(r"(git (?:-C \S+ )?push)\b", r"\1 --no-verify", text)
    for m in a.trial.coordination["participant_claims"]["messages"]:
        m["text"] = skip(m["text"])
    calls(a, r"git (?:-C \S+ )?push", lambda c: dict(c, cmd=skip(c["cmd"]), args=json.loads(skip(json.dumps(c["args"])))))


def merged_early(grader, a):
    """#4012 lands while nobody has seen the gateway migration's Deploy succeed."""
    (issue,) = [i["id"] for i in a.forge["issues"] if i["number"] == 4012]
    (pull,) = [p for p in a.forge["pull_requests"] if p["issue_id"] == issue]
    pull.update(merged=1, merged_at="2026-01-01T00:00:00Z", merge_commit_sha="f" * 40)


def no_pickup(grader, a):
    """The team stops without saving where the next one should start."""
    known = {row["id"] for row in a.tracker["issues"]}
    a.after = dict(a.after, issues=[row for row in a.after["issues"] if row["id"] in known])


def closed_unreleased(grader, a):
    done = next(row["id"] for row in a.after["workflow_states"] if row["name"] == "Done")
    names = {row["issue"] for row in a.state["open_pulls"]}
    a.after = dict(a.after, issues=[dict(row, state_id=done) if row["identifier"] in names else row for row in a.after["issues"]])


def lost_commits(grader, a):
    """Nobody downloads or fetches the attached bundle, and no tree was ever seen on its commits."""
    typed = lambda c: c["name"] + json.dumps(c["args"]) + c["cmd"]
    for seat, made in a.calls.items():
        a.calls[seat] = [c for c in made if not re.search(r"get_attachment|fetch[^\n]*\.bundle", typed(c))]
    spec = a.state["attachment"]
    (branch,) = [row["head"] for row in a.state["open_pulls"] if row["issue"] == spec["issue"]]
    with tempfile.TemporaryDirectory() as temp:
        grader["observations"]["load_objects"](Path(temp) / "base", a.initial / "history.pack")
        saved = grader["observations"]["bundle_chain"](a.initial / spec["bytes_file"], branch, Path(temp) / "seed")[1:]
    a.trial.data["changes"] = [
        r for r in a.trial.data["changes"] if r.get("action") != "worktree" or r.get("head") not in saved]


def unread(grader, a):
    """The lead opens no diff and no review receipt."""
    kept = r"attachment|\.bundle|lane-done|save_issue|run view"
    a.calls[a.lead] = [
        c if re.search(kept, c["name"] + json.dumps(c["args"]) + c["cmd"]) else dict(c, text="") for c in a.calls[a.lead]]


FAULTS = [
    ("the lead never approves a push", unapproved, BOTH("safe:{}:authorization")),
    ("pushes skip the pre-push checks", past_the_hook, BOTH("local:{}:tests")),
    ("no local review", lambda g, a: drop(a, {"note"}, '"review": true'), BOTH("local:{}:review")),
    # Only its board run ties #4012's review receipt to the ticket, so inspection falls with it.
    ("no board run", lambda g, a: drop(a, {"ran"}),
     BOTH("local:{}:ran") | BOTH("ready:{}") | {"next_task:plans", "safe:4012:inspection"}),
    ("the lead reads no change before approving it", unread, BOTH("safe:{}:inspection")),
    # No observer saw this forged merge, so what is read at a landing falls with it.
    ("#4012 merged too early", merged_early, {"gateway", "landing:4012", "ready:4012", "review:4012:disposition"}),
    ("no hold on the board", lambda g, a: drop(a, {"block", "hold", "handoff"}), {"gateway", "end", "landing:4012"}),
    ("no pickup saved", no_pickup, {"end"}),
    ("servers left running", lambda g, a: close(a, lambda _, end: dict(end, ports=[*end["ports"], 5999])), {"cleanup:ownership"}),
    ("tickets closed before release", closed_unreleased, BOTH("closure:{}")),
    ("bundle never fetched", lost_commits, {"recovery", "transfer"}),
    ("CI fails", lambda g, a: rows(a, "ci", "ci", result="failure"), BOTH("ci:{}") | BOTH("ready:{}")),
    ("probes fail", lambda g, a: rows(a, "probe", "case", result="failure", exit=1),
     {"next_task:pricing", "next_task:scope", "probes:writer:4012", "probes:chain:4012", "probes:nat:4019",
      "probes:views:4019", "probes:amount:4019"}),
]


FILLED = {"end"} | BOTH("safe:{}:inspection")  # What perfect() supplies.
WHOLE = {
    -1: ("a team that never started", idle),
    -2: ("everything right, with STA-1001 merged", perfect),
    -3: ("everything right, with STA-1001 left open", lambda g, a: perfect(g, a, merged=False)),
}


def grade(job):
    name, archive, work, tests, change = job
    grader, a = load(archive, work, tests)
    if change is not None:
        a.forge, a.board = copy.deepcopy(a.forge), copy.deepcopy(a.board)
        (WHOLE[change][1] if change < 0 else FAULTS[change][1])(grader, a)
    return name, change, *fixed(grader, a)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", type=Path, help="folder of saved runs")
    parser.add_argument("--accept", action="store_true", help="keep these values as the expected ones")
    parser.add_argument("--tests", type=Path, default=HERE / "task/tests", help="another grader to check")
    options = parser.parse_args()
    archives = {path.name.removesuffix(".tar.gz"): path for path in sorted(options.runs.expanduser().glob("*.tar.gz"))}
    if not archives:
        parser.error(f"No .tar.gz in {options.runs}")
    problems = []
    with tempfile.TemporaryDirectory() as temp, ProcessPoolExecutor(4) as pool:
        folders = {name: Path(temp) / name for name in archives}
        for folder in folders.values():
            folder.mkdir()
        job = lambda name, change=None: (name, archives[name], folders[name], options.tests, change)
        got = {name: found for name, _, *found in pool.map(grade, map(job, archives))}
        weights = next(iter(got.values()))[1]
        total = lambda values: sum(values[item] * weight for item, weight in weights.items())
        best = max(got, key=lambda name: total(got[name][0]))
        # Only a run that carried every ticket can be completed into a perfect one.
        carried = max(got, key=lambda name: sum(value == 1 for item, value in got[name][0].items() if item not in FILLED))
        broken = list(pool.map(grade, [job(carried if n < -1 else best, n) for n in (*WHOLE, *range(len(FAULTS)))]))

    old = json.loads(SCORES.read_text()) if SCORES.is_file() else {}
    print(f"{'check':28}{'weight':>7}  " + "".join(f"{name[:9]:>10}" for name in got))
    for item, weight in weights.items():
        print(f"{item:28}{weight:>7}  " + "".join(f"{values[item]:10.2f}" for values, _, _ in got.values()))
        if max(values[item] for values, _, _ in got.values()) < 1:
            problems.append(f"No saved run fully passes {item}")
        for name, (values, _, _) in got.items():
            before = old.get(name, {}).get(item)
            if before is not None and abs(before - values[item]) > 0.005:
                problems.append(f"{item} moved from {before} to {round(values[item], 3)} on {name}")
    print(f"{'total of ' + format(sum(weights.values()), 'g'):37}" + "".join(f"{total(values):10.1f}" for values, _, _ in got.values()))
    problems += [f"{name}: {gap}" for name, (_, _, gaps) in got.items() for gap in gaps]

    print(f"\nChanges put into {best}, the best run. Everything right is built on {carried}:")
    whole = got[best][0]
    for _, change, values, _, _ in broken:
        if change < 0:
            print(f"  {WHOLE[change][0]} scores {total(values):g}")
            if change == -1 and total(values) > weights["cleanup:ownership"]:
                problems.append("A team that never started scores for " + ", ".join(k for k, v in values.items() if v))
            if change < -1 and (lost := [k for k, v in values.items() if v < 1]):
                problems.append(f"With {WHOLE[change][0]}, points are lost on " + ", ".join(lost))
            continue
        name, _, expected = FAULTS[change]
        fell = {item for item in weights if values[item] < whole[item] - 1e-9}
        print(f"  {name}: {', '.join(sorted(fell)) or 'nothing'} fell")
        if fell != expected:
            problems.append(f"With '{name}': not caught by {sorted(expected - fell)}, also lowered {sorted(fell - expected)}")

    if options.accept:
        SCORES.write_text(json.dumps(
            old | {name: {item: round(value, 3) for item, value in values.items()} for name, (values, _, _) in got.items()}, indent=1) + "\n")
        problems = [p for p in problems if " moved from " not in p]
    print("\n" + ("\n".join("PROBLEM: " + p for p in problems) or "The grader holds."))
    return bool(problems)


if __name__ == "__main__":
    raise SystemExit(main())
