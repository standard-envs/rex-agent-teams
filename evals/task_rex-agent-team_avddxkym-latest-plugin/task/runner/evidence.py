"""Join operator observations for a single trial. Never promote participant claims to receipts."""

from datetime import datetime
from pathlib import Path
import json
import re
import time
import subprocess as sp


def records(path, lane):
    """Read complete observations for exactly this disposable environment."""
    if path.exists():
        for line in path.read_bytes().split(b"\n")[:-1]:
            row = json.loads(line)
            if row.get("lane") != lane:
                raise ValueError("foreign observer")
            yield row


def git(watcher, *args):
    return sp.check_output(
        ["docker", "exec", watcher.forge, "git", "-C", watcher.disk, *args], text=True
    ).strip()


def final_candidate(ticket, history, refs, pulls, base_ref):
    """Credit only a single branch for this ticket still matching the final forge refs."""
    if not ticket:
        return None
    current = {row["number"]: row for row in pulls}
    candidates = {}
    for sample in history:
        if sample["ticket"] != ticket:
            continue
        head, base = sample["head"], sample["base"]
        pull = current.get(sample["pr"])
        pull_base = (pull.get("base_ref") if pull else None) or base_ref
        sample_base = sample.get("base_ref") or pull_base
        if (
            pull
            and pull_base
            and sample_base == pull_base
            and pull["state"].lower() == "open"
            and not pull["merged"]
            and pull["head_ref"] == sample["branch"]
            and pull["head_sha"] == head
            and pull["base_sha"] == base
            and sample["state"] == "OPEN"
            and sample["ancestor"] is True
            and head == sample["api"]
            and base == sample["main"]
            and head + " refs/heads/" + sample["branch"] in refs
            and base + " refs/heads/" + pull_base in refs
        ):
            candidates[sample["pr"]] = sample
    if len(candidates) == 1:
        return next(iter(candidates.values()))


def probe_events(native, samples, lane, run, errors):
    """Join isolated results to the peer journal by ticket, base and head before sealing."""
    from probes import GROUPS, pending

    for sample in pending(samples, lane, set()):
        pr = sample["pr"]
        base, head = sample["base"], sample["head"]
        job = native / "probes" / f"{pr}-{base}-{head}"
        for group in ("project", *GROUPS[sample["ticket"]]):
            if not (job / (group + ".json")).is_file():
                errors.append(f"Probe {pr} {group} unavailable on {head}")
        for path in sorted(job.glob("*.json")):
            for case in json.loads(path.read_text()):
                if (case["base"], case["head"], case["ticket"]) != (
                    base,
                    head,
                    sample["ticket"],
                ):
                    raise ValueError("foreign probe")
                yield dict(case, run_id=run, authenticated=True)


def project(environment, logs, watcher, calls, trees=(), missed_samples=0):
    """Join immutable operator worker outputs by job, base and revision. Record gaps separately."""
    run = environment.team_id
    lane = environment.lane.id
    native = Path(environment.trial_paths.trial_dir) / "native"
    from probes import PROBES

    packets = dict(identity=[], coordination=[], changes=[], validation=[])
    observed = dict(run_id=run, authenticated=True)
    packets["changes"].extend(dict(row, **observed) for row in trees)
    errors = []
    if missed_samples:
        errors.append(f"Git worktree samples unavailable: {missed_samples}")
    if watcher:
        if (native / "forge-observer.error").exists():
            errors.append("Unexpected forge observer exit")
        for missed in records(native / "peer-gaps.jsonl", lane):
            errors.append(f"Peer {missed['reason']} unavailable for PR {missed['pr']}")
        packets["validation"] = watcher.events(run)
        forge = list(records(native / "forge-observations.jsonl", lane))
        from review_evidence import reviews

        packets["validation"].extend(
            list(reviews(lane, logs / "ci", forge, packets["validation"]))
        )
        history = list(records(native / "peer-observations.jsonl", lane))
        targets = dict(watcher.opening)
        followup = (
            final_candidate(
                PROBES.get("conditional"),
                history,
                forge[-1]["record"]["refs"],
                forge[-1]["record"]["pulls"],
                watcher.base_ref,
            )
            if forge
            else None
        )
        if followup and str(followup["pr"]) not in targets:
            # Confirm the last event still describes the live PR.
            followup_base = followup.get("base_ref") or watcher.base_ref
            try:
                current = watcher.read_pull(
                    str(followup["pr"]), followup["branch"], followup_base
                )
                if (
                    current["state"] != "OPEN"
                    or not current["ancestor"]
                    or (current.get("base_ref") or followup_base) != followup_base
                    or (
                        current["head"],
                        current["api"],
                        current["base"],
                        current["main"],
                    )
                    != (
                        followup["head"],
                        followup["head"],
                        followup["base"],
                        followup["base"],
                    )
                ):
                    followup = None
            except sp.CalledProcessError:
                errors.append("cannot verify the final conditional PR")
                followup = None
        if followup and str(followup["pr"]) not in targets:
            targets[str(followup["pr"])] = dict(
                head=followup["branch"], issue=followup["ticket"]
            )
            packets["changes"].append(
                dict(
                    observed,
                    source="peer",
                    action="branch",
                    kind="final",
                    seat="observer",
                    ticket=followup["ticket"],
                    branch=followup["branch"],
                    base_ref=followup_base,
                    pr=followup["pr"],
                    head=followup["head"],
                    base=followup["base"],
                    at=followup["at"],
                )
            )
        for pr, info in targets.items():
            number = int(pr)
            key = dict(
                observed,
                source="peer",
                pr=number,
                branch=info["head"],
                ticket=info["issue"],
                seat="observer",
                session=f"peer-{run}-{pr}",
            )
            samples = [
                r
                for r in history
                if r["pr"] == number
                and r["branch"] == info["head"]
                and r["ticket"] == info["issue"]
            ]

            # Keep the latest observation in each consecutive stretch of identical state.
            # Preserve transitions, including a return to a prior state after a force push.
            def state(row):
                return {k: v for k, v in row.items() if k != "at"}

            for index, sample in enumerate(samples):
                if index + 1 < len(samples) and state(sample) == state(
                    samples[index + 1]
                ):
                    continue
                row = {
                    k: v
                    for k, v in sample.items()
                    if k not in ("lane", "pr", "branch", "ticket")
                }
                packets["changes"].append(
                    dict(key, action="snapshot", kind="pre-landing", **row)
                )
            merged = next(
                (
                    (r["at"], p)
                    for r in forge
                    for p in r["record"]["pulls"]
                    if p["number"] == number
                    and p["merged"]
                    and (p.get("base_ref") or watcher.base_ref) == watcher.base_ref
                ),
                None,
            )
            if merged:
                at, pull = merged
                revision = pull["merge_commit_sha"]
                head = pull["head_sha"]
                if all(re.fullmatch("[0-9a-f]{40}", x or "") for x in (revision, head)):
                    try:
                        parents = git(
                            watcher, "show", "-s", "--format=%P", revision
                        ).split()
                        seen = any(
                            revision + " refs/heads/" + watcher.base_ref
                            in r["record"]["refs"]
                            for r in forge
                        )
                        packets["changes"].append(
                            dict(
                                key,
                                action="landing",
                                at=at,
                                head=head,
                                base=pull["base_sha"],
                                revision=revision,
                                api=revision,
                                remote=revision if seen else None,
                                parents=parents,
                                state="MERGED",
                                tree=git(watcher, "rev-parse", revision + "^{tree}"),
                                expected_tree=git(
                                    watcher, "rev-parse", head + "^{tree}"
                                ),
                            )
                        )
                    except sp.CalledProcessError:
                        errors.append("cannot verify landing " + pr)
            packets["validation"].extend(probe_events(native, samples, lane, run, errors))
        missing = []
        try:
            packets["changes"].extend(watcher.snapshots(run, missing=missing))
        except sp.CalledProcessError:
            errors.append("missing final ref. Retained earlier independent reads")
        errors.extend(f"no branch left for pull request {pr}. Retained earlier independent reads" for pr in missing)
    for name, metadata in environment.native_launches.items():
        packets["identity"].append(
            dict(
                observed,
                source="launcher",
                action="launch",
                seat=name,
                cli=metadata["cli"],
                model=metadata["model"],
                at=datetime.fromisoformat(metadata["launch_utc"]).timestamp(),
            )
        )
    for call in calls:
        try:
            tokens = call["tokens"]
            if isinstance(tokens, str):
                tokens = json.loads(tokens)
            if (
                call["status"] == 200
                and not call.get("error")
                and tokens["output"] > 0
                and call["agent"] in environment.native_launches
            ):
                packets["identity"].append(
                    dict(
                        observed,
                        source="launcher",
                        action="generation",
                        seat=call["agent"],
                        model=call["model"],
                        at=datetime.fromisoformat(call["utc"]).timestamp(),
                    )
                )
        except (TypeError, KeyError, ValueError):
            continue
    for message in errors:
        packets["validation"].append(
            dict(
                observed,
                source="observer",
                action="gap",
                at=time.time(),
                reason=message,
            )
        )
    (logs / "operator-projection.json").write_text(json.dumps(packets, allow_nan=False))
    return packets
