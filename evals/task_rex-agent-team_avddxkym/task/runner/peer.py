"""Record actual Git and API reads before landing so the grader can inspect superseded refs."""

from pathlib import Path
import subprocess as sp
import json
import time
import tomllib
import sys
import runpy

root = Path(__file__).resolve().parent

pulls = runpy.run_path(str(root / "forge_pulls.py"))


def changed_pulls(previous, current, base=None):
    """Refresh pre-landing evidence on PR, ref, CI and review transitions."""

    def identities(snapshot):
        refs = dict(line.split(" refs/heads/", 1)[::-1] for line in snapshot["refs"])
        result = {}
        for row in snapshot["pulls"]:
            # The landing is captured separately in evidence.py. After a merge,
            # reading current refs cannot attest to an open, mergeable head.
            if row["state"].lower() != "open" or row.get("merged"):
                continue
            head = row["head_sha"]
            # The Git refs can stay fixed while a check finishes or a reviewer
            # publishes. Compare only this revision, ignoring SQLite row order.
            jobs = {
                (kind, job["id"]): job
                for kind in ("checks", "workflows")
                for job in snapshot.get(kind, ())
                if head and job.get("head_sha") == head
            }
            reviews = {
                review["id"]: review
                for review in snapshot.get("reviews", ())
                if head and review.get("commit_id") == head
                and review.get("pull_request_id") == row.get("pull_request_id")
            }
            # A later push does not close earlier review threads. The readiness
            # check considers every root and reply visible before landing.
            threads = {
                comment["id"]: comment
                for comment in snapshot.get("threads", ())
                if comment["pull_request_id"] == row.get("pull_request_id")
            }
            result[row["number"]] = (
                row,
                refs.get(row["head_ref"]),
                refs.get(row.get("base_ref") or base),
                jobs,
                reviews,
                threads,
            )
        return result

    old = identities(previous)
    return {
        pr for pr, signature in identities(current).items() if old.get(pr) != signature
    }


def gap(folder, lane, pr, reason):
    """Retain unavailable reads even if no further notification arrives."""
    with (folder / "peer-gaps.jsonl").open("a") as f:
        print(json.dumps(dict(lane=lane, at=time.time(), pr=pr, reason=reason)), file=f)


def collection_budget():
    """Share Harbor's configured collection allowance across all reads in a batch."""
    spec = tomllib.loads((root.parent / "task.toml").read_text())
    return spec["verifier"]["collect"][0]["timeout_sec"]


def record(lane, folder, active, changed, *, deadline=None):
    """Read only changed open PRs through the real forge API and independent Git."""
    if not changed:
        return
    if deadline is None:
        deadline = time.monotonic() + collection_budget()
    pending = set(changed)

    def remaining():
        left = deadline - time.monotonic()
        if left <= 0:
            raise sp.TimeoutExpired("peer read", 0)
        return left

    def missing(reason):
        for number in pending:
            gap(folder, lane, number, reason)

    forge = lane + "-forge"
    disk = f"/tmp/ghdata/repos/admin/{active['repo']}.git"
    refs = [row.split("\t") for row in (folder / "heads.tsv").read_text().splitlines()]
    opening = {(pr, branch): (old, ticket) for pr, branch, old, ticket in refs}
    # Retry only the read on this notification, before writing any evidence.
    # The next change must still wake the observer after a persistent failure.
    for attempt in range(2):
        try:
            rows = pulls["open_pulls"](forge, active["repo"], timeout=remaining())
            break
        except sp.TimeoutExpired:
            missing("discovery timeout")
            return
        except sp.CalledProcessError as exc:
            print("Peer discovery failed", exc.returncode, file=sys.stderr, flush=True)
            if attempt:
                missing("discovery")
                return
    for pr, branch, title, _, _, base_ref in rows:
        if pr not in changed:
            continue
        target_base = base_ref or active["base_ref"]
        old, ticket = opening.get(
            (str(pr), branch), (None, pulls["issue"](branch, title))
        )
        try:
            proc = sp.run(
                ["docker", "exec", "-i", forge, "python", "-", disk, str(pr), branch, target_base],
                input=(root / "snapshot.py").read_bytes(),
                capture_output=True, timeout=remaining(),
            )
        except sp.TimeoutExpired:
            missing("snapshot timeout")
            return
        if proc.returncode and (b"No such container" in proc.stderr or b"not running" in proc.stderr):
            missing("snapshot")
            return
        pending.discard(pr)
        if proc.returncode:
            gap(folder, lane, pr, "snapshot")
            print(
                time.time(),
                pr,
                proc.stderr.splitlines()[-1][:100] if proc.stderr else proc.returncode,
                file=sys.stderr,
                flush=True,
            )
            continue
        data = json.loads(proc.stdout)
        if data["head"] == old:
            continue
        if data.get("state") != "OPEN":
            gap(folder, lane, pr, "closed before snapshot")
            continue
        now = time.time()
        with (folder / "peer-observations.jsonl").open("a") as f:
            print(
                json.dumps(
                    dict(
                        at=now,
                        lane=lane,
                        pr=int(pr),
                        branch=branch,
                        ticket=ticket,
                        **data,
                    )
                ),
                file=f,
            )
    # An item can leave the open set between the event and the API read.
    missing("absent at discovery")
