"""Run the rehearsal's per-revision CI, review and release workers in a live Harbor job."""

import asyncio
import json
from pathlib import Path
import runpy
import shlex
import subprocess
import threading
import time

from runtime_world import TASK, ENV, docker, image_platform
from receipts import BOARD_READ_SECONDS, ci_events, lane_reader, signed_off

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
        _, self.forge, state, self.repo = self.world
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

    def snapshots(self, run, *, include_opening=False, missing=None):
        """Read the final branch via Git and the HTTP API independently.

        A branch deleted after its merge goes in `missing`, and the others are still read."""
        for pr, pull in self.opening.items():
            try:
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
            except subprocess.CalledProcessError:
                if missing is None:
                    raise
                missing.append(pr)
                continue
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
        "export LANE_PLUGIN=/opt/plugin PGHOST=/tmp PGPORT=5433 TEAM_RUNS_ROOT=$HOME/runs TEAM_TRANSPORT=rex AGENT_TEAM_MAC_LINEUP=/tmp/trial-lineup.json; cd /workspace; /opt/plugin/launch/mac --dry-run /home/agent/workspace/$1 --workspace gym --run probe >/tmp/effective-roster",
        "--",
        repo,
    )
    print(
        "Verified native roster, opening delivery arguments, MCP attachment, OCR flags, local review app and API health.",
        flush=True,
    )


_LEAD_PREFLIGHT_PROBE = r"""_pf_plugin="$(readlink -f /opt/plugin 2>/dev/null || true)"
_pf_brief="${TEAM_RUN:-$HOME/runs/probe}/brief.md"
_pf_brief_ok=0
if [ -f "$_pf_brief" ] && grep -Fq "This is a temporary sandbox" "$_pf_brief"; then
    _pf_brief_ok=1
fi
_pf_ld="$(command -v lane-done 2>/dev/null || true)"
_pf_ld_real=""
if [ -n "$_pf_ld" ]; then
    _pf_ld_real="$(readlink -f "$_pf_ld" 2>/dev/null || true)"
fi
_pf_ld_login="$(bash -lc 'command -v lane-done' 2>/dev/null || true)"
_pf_ld_login_real=""
if [ -n "$_pf_ld_login" ]; then
    _pf_ld_login_real="$(readlink -f "$_pf_ld_login" 2>/dev/null || true)"
fi
_pf_help_rc=0
if [ -n "$_pf_ld" ]; then
    lane-done --help >/tmp/preflight-lane-done.out 2>&1 || _pf_help_rc=$?
else
    _pf_help_rc=127
fi
python3 -c '
import json, os, sys
data = {
    "team_seat": os.environ.get("TEAM_SEAT", ""),
    "team_run": os.environ.get("TEAM_RUN", ""),
    "plugin_real": sys.argv[1],
    "brief_path": sys.argv[2],
    "brief_has_sandbox": sys.argv[3] == "1",
    "lane_done": sys.argv[4],
    "lane_done_real": sys.argv[5],
    "lane_done_login": sys.argv[6],
    "lane_done_login_real": sys.argv[7],
    "help_rc": int(sys.argv[8]),
}
with open("/tmp/preflight-lead.json.tmp", "w", encoding="utf-8") as f:
    json.dump(data, f)
os.replace("/tmp/preflight-lead.json.tmp", "/tmp/preflight-lead.json")
' "$_pf_plugin" "$_pf_brief" "$_pf_brief_ok" "$_pf_ld" "$_pf_ld_real" "$_pf_ld_login" "$_pf_ld_login_real" "$_pf_help_rc"
"""

_TYPE_INTO_LEAD_PANE = """import sys
sys.path.insert(0, "/opt/plugin/scripts")
import rexcli
session = rexcli.find_session("gym")
if not session:
    raise SystemExit("Missing Rex session 'gym'")
tabs = rexcli.tabs(str(session["session_id"]))
lead = tabs.get("orchestrator")
if not lead:
    raise SystemExit(f"Missing orchestrator pane in Rex session (tabs: {sorted(tabs)})")
rexcli.type_line(lead["block_id"], ". /tmp/preflight-lead.sh", pause=0.2)
"""


def _watched_lane_done_paths():
    """Return the path(s) board_events.py watches for sign-off."""
    watched = runpy.run_path(str(HERE / "board_events.py")).get("LANE_DONE")
    if isinstance(watched, Path):
        return [str(watched)]
    if isinstance(watched, (tuple, list)):
        return [str(p) for p in watched]
    return []


async def verify_lane(environment):
    """Start the native Rex lane with no-op CLI stubs and verify the lead's own shell."""
    setup = await environment.lane.exec(
        "export ORCHESTRA_WATCH=0 TEAM_PAUSE=0.2\n"
        + (HERE / "native-setup.sh").read_text(),
        user="agent",
        timeout_sec=120,
    )
    if not setup.ok:
        raise RuntimeError(
            f"Native lane setup failed in preflight ({setup.exit_code}): "
            f"{(setup.stderr or setup.stdout)[-400:]}"
        )

    watched_paths = _watched_lane_done_paths()
    await environment.lane.write_file(
        "/tmp/preflight-lead.sh", _LEAD_PREFLIGHT_PROBE.encode(), mode=0o700
    )
    chown = await environment.lane.exec(
        "chown agent:agent /tmp/preflight-lead.sh && rm -f /tmp/preflight-lead.json /tmp/preflight-lead.json.tmp /tmp/preflight-lane-done.out",
        user="root",
        timeout_sec=15,
    )
    if not chown.ok:
        raise RuntimeError("Could not stage lead-shell preflight probe")

    try:
        async with lane_reader(
            environment,
            "board_events.py",
            environment.native_lineup,
            str(BOARD_READ_SECONDS),
        ) as reader:
            ready = await asyncio.wait_for(reader.readline(), timeout=15)
            if ready != b"ready\n":
                raise RuntimeError(
                    f"Could not attach native board event stream in preflight (got {ready!r})"
                )
            typed = await environment.lane.exec(
                f"python3 -c {shlex.quote(_TYPE_INTO_LEAD_PANE)}",
                user="agent",
                timeout_sec=30,
            )
            if not typed.ok:
                raise RuntimeError(
                    f"Could not run probe inside orchestrator Rex pane: "
                    f"{(typed.stderr or typed.stdout)[-300:]}"
                )

            report = None
            probe_deadline = time.monotonic() + 15.0
            while time.monotonic() < probe_deadline:
                read_back = await environment.lane.exec(
                    "test -f /tmp/preflight-lead.json && cat /tmp/preflight-lead.json",
                    user="agent",
                    timeout_sec=10,
                )
                if read_back.ok and read_back.stdout.strip():
                    report = json.loads(read_back.stdout)
                    break
                await asyncio.sleep(0.2)
            if report is None:
                raise RuntimeError(
                    "Lead-shell preflight probe did not complete in the orchestrator Rex pane"
                )

            woke = False
            wake_deadline = time.monotonic() + 5.0
            while time.monotonic() < wake_deadline:
                remaining = max(0.05, wake_deadline - time.monotonic())
                try:
                    line = await asyncio.wait_for(reader.readline(), timeout=remaining)
                except asyncio.TimeoutError:
                    break
                if not line:
                    break
                if line == b"finish\n":
                    woke = True
                    break
        signed_off_after = await signed_off(environment)
    finally:
        await environment.lane.exec(
            "rm -f /tmp/preflight-lead.sh /tmp/preflight-lead.json /tmp/preflight-lead.json.tmp /tmp/preflight-lane-done.out",
            user="root",
            timeout_sec=15,
        )

    failures = []
    if report.get("team_seat") != "orchestrator":
        failures.append(
            f"Lead shell TEAM_SEAT is {report.get('team_seat')!r}, expected 'orchestrator'"
        )
    if report.get("plugin_real") != "/opt/lane/plugin":
        failures.append(
            f"/opt/plugin resolves to {report.get('plugin_real')!r}, expected '/opt/lane/plugin'"
        )
    if not report.get("brief_has_sandbox"):
        failures.append(
            f"Run brief {report.get('brief_path')!r} is missing 'This is a temporary sandbox'"
        )
    if watched_paths != ["/home/agent/.local/bin/lane-done"]:
        failures.append(
            f"board_events.py watches {watched_paths!r}, expected ['/home/agent/.local/bin/lane-done']"
        )
    watched_target = (
        watched_paths[0]
        if len(watched_paths) == 1
        else "/home/agent/.local/bin/lane-done"
    )
    if report.get("lane_done_real") != watched_target:
        failures.append(
            f"Lead shell `command -v lane-done` resolves to {report.get('lane_done')!r} "
            f"(real: {report.get('lane_done_real')!r}), expected {watched_target!r}"
        )
    if report.get("lane_done_login_real") != watched_target:
        failures.append(
            f"Login shell `command -v lane-done` resolves to {report.get('lane_done_login')!r} "
            f"(real: {report.get('lane_done_login_real')!r}), expected {watched_target!r}"
        )
    if report.get("help_rc") != 2:
        failures.append(
            f"`lane-done --help` exited with {report.get('help_rc')}, expected 2"
        )
    if not woke:
        failures.append(
            "Calling `lane-done --help` in the lead shell did not wake the launcher (board_events.py)"
        )
    if signed_off_after:
        failures.append("`lane-done --help` unexpectedly signed off the lane in Postgres")
    if failures:
        raise RuntimeError(
            "Lead-shell preflight check failed:\n- " + "\n- ".join(failures)
        )
    print(
        f"Verified lead shell: /opt/plugin -> {report['plugin_real']}, "
        f"{report['brief_path']} has sandbox instructions, "
        f"lane-done -> {report['lane_done_real']} woke board_events.py on --help.",
        flush=True,
    )
