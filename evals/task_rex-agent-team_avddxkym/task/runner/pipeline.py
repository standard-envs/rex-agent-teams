"""Run the rehearsal's per-revision CI, review and release workers in a live Harbor job."""

import json
from pathlib import Path
import runpy
import threading
import time

from runtime_world import TASK, ENV, docker, image_platform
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
        self.platform = image_platform(self.image)
        lane, self.forge, state, self.repo = self.world
        self.base_ref = state["base_ref"]
        self.disk = f"/tmp/ghdata/repos/admin/{self.repo}.git"
        self.opening = {str(p["number"]): p for p in state["open_pulls"]}
        self.plan = json.loads((ENV / "ci.json").read_bytes())
        self.suites = self.plan.get("pulls", {})
        self.default_suites = runpy.run_path(str(TASK / "ci.py"))["followup_suites"](
            self.plan
        )
        self.tickets = {pr: row["issue"] for pr, row in self.opening.items()}
        self.stopping = threading.Event()
        self.output = logs / "ci"
        self.review = environment.config["review"]

    def prepare_review(self):
        """Install the reviewer before a native client can start billing."""
        self.reviewer = runpy.run_path(str(TASK / "review.py"))["reviewer"](
            self.world,
            self.platform,
            self.review["model"],
            self.review["effort"],
            report=self.output.parent / "review-inputs.json",
        )

    def watch(self):
        """Serve the same CI and review pipeline as the interactive rehearsal."""
        ci = runpy.run_path(str(TASK / "ci.py"))
        ci["watch"](
            self.world,
            self.platform,
            self.output,
            self.reviewer,
            stopping=self.stopping,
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
                    ticket=self.tickets.get(pr, report.get("ticket")),
                    suites=self.suites.get(pr, self.default_suites),
                )
            )
        return rows

    def read_pull(self, pr, branch, base_ref=None):
        """Check the pull request and its Git refs together at collection time."""
        args = [self.disk, pr, branch]
        if base_ref is not None:
            args.append(base_ref)
        return json.loads(
            docker(
                "exec",
                "-i",
                self.forge,
                "python",
                "-",
                *args,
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


def verify(environment, logs):
    """Check the local review app and the prepared CLI lineup before a billed trial."""
    lane, service, state, repo = environment.world
    lookup = runpy.run_path(str(HERE / "forge_pulls.py"))["open_pulls"]
    discovered = {
        (n, branch) for n, branch, *_ in lookup(service, repo)
    }
    if any(
        (int(pr["number"]), pr["head"]) not in discovered for pr in state["open_pulls"]
    ):
        raise RuntimeError("Follow-up discovery cannot see the restored PRs")
    review = runpy.run_path(str(TASK / "review.py"))
    options = review["source_options"](
        environment.world, report=logs / "review-inputs.json"
    )
    review["check_options"](service, options)
    review["setup_forge"](environment.world)
    docker(
        "exec",
        "-u",
        "agent",
        lane,
        "bash",
        "-ec",
        "export LANE_PLUGIN=/opt/lane/plugin PGHOST=/tmp PGPORT=5433 TEAM_RUNS_ROOT=$HOME/runs TEAM_TRANSPORT=rex AGENT_TEAM_MAC_LINEUP=/tmp/trial-lineup.json; cd /workspace; /opt/lane/plugin/launch/mac --dry-run /home/agent/workspace/$1 --workspace gym --run probe >/tmp/effective-roster",
        "--",
        repo,
    )
    from board_events import LANE_DONE

    # The lane must be a real one: one plugin, the lane's own section in the brief, and the
    # lane-done that a seat's shell finds is the one the launcher waits for.
    docker(
        "exec",
        "-u",
        "agent",
        lane,
        "bash",
        "-lc",
        "fail() { echo \"The lane differs from a real one: $1\" >&2; exit 1; }; "
        "test ! -e /opt/plugin || fail 'a second plugin in /opt/plugin'; "
        "grep -q '^## This is a temporary sandbox' /opt/lane/plugin/templates/team-run/brief.md"
        " || fail 'the brief lacks the sandbox section'; "
        "test \"$(command -v lane-done)\" = \"$1\" || fail 'lane-done is not the one watched'",
        "--",
        str(LANE_DONE),
    )
    print(
        "Verified native roster, opening delivery arguments, MCP attachment, OCR flags, local review app and API health.",
        flush=True,
    )
