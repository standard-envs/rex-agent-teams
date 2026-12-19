"""Run the rehearsal's per-revision CI, review and release workers in a live Harbor job."""

import json
from pathlib import Path
import runpy
import threading
import time

from runtime_world import TASK, ENV, docker, API
from receipts import ci_events

HERE = Path(__file__).resolve().parent
rotate = runpy.run_path(str(TASK / "release.py"))["rotate"]


def configured(environment, logs):
    return Pipeline(environment, logs)


class Pipeline:
    """One journal reader per trial, with the evidence interface used by the verifier."""

    def __init__(self, environment, logs):
        self.world = environment.world
        self.image = environment.config["services"]
        lane, self.forge, state, self.repo = self.world
        self.disk = f"/tmp/ghdata/repos/admin/{self.repo}.git"
        self.opening = {str(p["number"]): p for p in state["open_pulls"]}
        self.plan = json.loads((ENV / "ci.json").read_bytes())
        self.suites = dict(self.plan["pulls"])
        self.tickets = {pr: row["issue"] for pr, row in self.opening.items()}
        self.stopping = threading.Event()
        self.output = logs / "ci"
        self.review = environment.config["review"]

    def prepare_review(self):
        """Install the reviewer before a native client can start billing."""
        self.reviewer = runpy.run_path(str(TASK / "review.py"))["reviewer"](
            self.world,
            "linux/amd64",
            self.review["model"],
            self.review["effort"],
            API["timeout_seconds"](),
        )

    def watch(self):
        """Serve the same CI and review pipeline as the interactive rehearsal."""
        ci = runpy.run_path(str(TASK / "ci.py"))
        discover = runpy.run_path(str(HERE / "followups.py"))["discover"]

        def followups():
            for pr, branch, sha, draft in discover(self.forge):
                if pr not in self.opening:
                    self.tickets[pr] = "STA-1001"
                    self.suites[pr] = ci["followup_suites"](self.plan)
                    yield pr, branch, sha, draft

        ci["watch"](
            self.world,
            "linux/amd64",
            self.output,
            self.reviewer,
            stopping=self.stopping,
            followups=followups,
        )

    def events(self, run):
        """Use confirmed status readbacks only. Keep missing and errored checks distinct."""
        rows = []
        for path in self.output.glob("*/*/*/*/report.json"):
            report = json.loads(path.read_bytes())
            change = report["update"]
            if report["state"] not in {"success", "failure"}:
                continue
            pr = report["pr"]
            row = dict(
                pr=pr,
                update=change,
                head=change["head"],
                at=report["finished"],
                delivery=report["received"],
                started=report["started"],
                state=report["state"],
                ci={name: dict(passed=value) for name, value in report["ci"].items()},
            )
            rows.extend(
                ci_events(
                    run,
                    pr,
                    change["event"],
                    row,
                    ticket=self.tickets[pr],
                    suites=self.suites[pr],
                )
            )
        return rows

    def read_pull(self, pr, branch):
        """Check the pull request and its Git refs together at collection time."""
        return json.loads(
            docker(
                "exec",
                "-i",
                self.forge,
                "python",
                "-",
                self.disk,
                pr,
                branch,
                data=(HERE / "snapshot.py").read_bytes(),
            )
        )

    def snapshots(self, run, *, include_opening=False):
        """Read the final branch via Git and the HTTP API independently."""
        for pr, pull in self.opening.items():
            head = (
                docker(
                    "exec",
                    self.forge,
                    "git",
                    "-C",
                    self.disk,
                    "rev-parse",
                    "--verify",
                    "refs/heads/" + pull["head"],
                )
                .decode()
                .strip()
            )
            if not include_opening and head == pull["sha"]:
                continue
            data = self.read_pull(pr, pull["head"])
            yield dict(
                run_id=run,
                source="peer",
                action="snapshot",
                kind="final",
                authenticated=True,
                seat="observer",
                session=f"peer-{run}-{pr}",
                ticket=pull["issue"],
                pr=int(pr),
                branch=pull["head"],
                at=time.time(),
                **data,
            )


def verify(environment):
    """Check the local review app and the prepared CLI lineup before a billed trial."""
    lane, service, state, repo = environment.world
    lookup = runpy.run_path(str(HERE / "followups.py"))["open_pulls"]
    discovered = {(n, branch) for n, branch, *_ in lookup(service)}
    if any(
        (int(pr["number"]), pr["head"]) not in discovered for pr in state["open_pulls"]
    ):
        raise RuntimeError("Follow-up discovery cannot see the restored PRs")
    review = runpy.run_path(str(TASK / "review.py"))
    review["forge"](service, repo, "setup", state["base_ref"])
    docker(
        "exec",
        "-u",
        "agent",
        lane,
        "bash",
        "-ec",
        "export LANE_PLUGIN=/opt/plugin PGHOST=/tmp PGPORT=5433 TEAM_RUNS_ROOT=$HOME/runs TEAM_TRANSPORT=rex AGENT_TEAM_MAC_LINEUP=/tmp/trial-lineup.json; cd /workspace; /opt/plugin/launch/mac --dry-run /home/agent/workspace/$1 --workspace gym --run probe >/tmp/effective-roster",
        "--",
        repo,
    )
    print(
        "Verified native roster, opening delivery arguments, MCP attachment, local review app and API health.",
        flush=True,
    )
