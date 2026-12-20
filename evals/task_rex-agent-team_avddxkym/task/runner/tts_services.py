"""Launch the source-built lane behind the Harbor hub with one isolated application sidecar."""

import asyncio
import json
import os
import shlex
import runtime_world as world
from pathlib import Path
import time

from team_harness.harbor import (
    TeamAgent as BaseAgent,
    TeamEnvironment as BaseEnvironment,
)
from team_harness.sandbox import NetworkPolicy, SandboxSpec

HERE = Path(__file__).resolve().parent


class TeamEnvironment(BaseEnvironment):
    lane = None

    def __init__(self, *args, keep_containers=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.keep_world = str(keep_containers).lower() == "true"
        self.retained = False
        self.observers = []

    async def _start(self):
        if self.backend_name != "docker":
            raise ValueError("The shared Rex recipe requires Docker")
        self.config = world.configuration()
        self.preflight = os.environ.get("REX_PREFLIGHT") == "1"
        # Keep the normal hub, one token per seat, and no per-seat workspaces.
        services = self.team_agent_services
        self.team_agent_services = []
        self.team_workdir = None
        try:
            await super()._start()
        finally:
            self.team_agent_services = services
        self.lane = await self.team_backend.create(
            SandboxSpec(
                team=self.team_id,
                name="lane",
                role="agent",
                image=self.config["image"],
                cpus=4,
                memory_mb=8192,
                ttl_sec=10800,
                network=NetworkPolicy("none"),
            ),
            hub=self.hub.sandbox,
        )
        self.agents["lane"] = self.lane
        self._ledger(
            event="created", member="lane", sandbox=self.lane.id, network="none"
        )
        dest = Path(self.trial_paths.trial_dir) / "native"
        dest.mkdir(mode=0o700)

        await asyncio.to_thread(world.start, self, dest)

    async def _apply_network_policy(self, network_policy):
        from team_harness.harbor.environment import to_team_policy

        policy = to_team_policy(
            network_policy, [] if self.team_sealed else self._hub_extra_hosts()
        )
        await self.hub.sandbox.set_network(policy)
        # No phase may turn on public access in the shared workspace.
        if self.lane:
            await self.lane.set_network(NetworkPolicy("none"))

    async def _retain(self):
        """End billing and host logging while leaving this exact world inspectable."""
        if self.retained:
            return
        try:
            if self.hub:
                await self.seal()
        finally:
            await asyncio.to_thread(world.stop, self, delete=False)
        enter = (
            f"docker exec -it -u agent -w /workspace {shlex.quote(self.lane.id)} bash"
            if self.lane
            else None
        )
        self._ledger(
            enter=enter,
            event="retained",
            lane=self.lane.id if self.lane else None,
            hub=self.hub.sandbox.id if self.hub else None,
            services=getattr(self, "sidecar", None),
        )
        self.retained = True
        if enter:
            print(f"Enter retained Rex lane: {enter}", flush=True)

    async def stop(self, delete):
        if not delete or self.keep_world:
            return await self._retain()
        await super().stop(delete)

    async def _delete_all(self):
        # Team Harness calls this directly when startup raises, bypassing stop.
        if self.keep_world:
            return await self._retain()
        try:
            if self.lane:
                await asyncio.to_thread(world.stop, self)
        finally:
            await super()._delete_all()


class TeamAgent(BaseAgent):
    control_only = False

    async def setup(self, environment):
        self.spec = self._group(environment)
        environment.team_agent = True
        from routes import install

        if not self.control_only:
            # The grader and the native lineup must agree before a seat can incur cost.
            actual = await environment.lane.exec(
                "cat /tmp/trial-roster.json", user="agent"
            )
            if not actual.ok:
                raise RuntimeError("Missing native roster")
            roster = json.loads(actual.stdout)
            by_name = {
                "orchestrator": roster["orchestrator"],
                **{f"agent{i}": seat for i, seat in enumerate(roster["seats"], 1)},
            }
            native = {
                name: (
                    row["cli"],
                    row["model"].replace("{reasoning}", row.get("reasoning", "")),
                )
                for name, row in by_name.items()
            }
            if {m.name: (m.cli, m.model) for m in self.spec.members} != native:
                raise RuntimeError(
                    "Native roster and mapped team differ. Check seat names, CLIs and models."
                )
        await install(environment)
        if environment.models and self.control_only:
            raise RuntimeError("Controls require a clean provider environment")
        if not self.control_only:
            from launch import opening, opening_args

            if not environment.models and not environment.preflight:
                raise RuntimeError("Missing team model routes")
            if not environment.config.get("map"):
                raise RuntimeError(
                    "Install the reviewed native opening before a model run"
                )
            targets = opening(environment.config, environment.team_seats)
            for name, text in targets.items():
                path = "/tmp/opening-" + name
                argv = opening_args(environment.config, name, text)
                await environment.lane.write_file(
                    path, json.dumps(argv).encode(), mode=0o600
                )
                handed = await environment.lane.exec(
                    "chown agent:agent " + shlex.quote(path), user="root"
                )
                if not handed.ok:
                    raise RuntimeError("Could not stage the private opening")
        from launch import completion_query, launch_records

        lineup = await environment.lane.exec(
            "jq -er .lineup /tmp/trial-lineup.json", user="agent"
        )
        if not lineup.ok:
            raise RuntimeError("Missing native lineup")
        environment.native_lineup = lineup.stdout.strip()
        completion_query(environment.native_lineup)
        if not self.control_only:
            environment.opening_recipients = list(targets)
            environment.native_launches = launch_records(environment.team_seats)
        if environment.preflight:
            from pipeline import verify

            await asyncio.to_thread(verify, environment, self.logs_dir)
            return
        from pipeline import configured

        environment.pipeline = configured(environment, self.logs_dir)
        await asyncio.to_thread(environment.pipeline.prepare_review)
        from receipts import observe_startup

        async with observe_startup(environment):
            environment.native_started = time.monotonic()
            result = await environment.lane.exec(
                (HERE / "native-setup.sh").read_text(), user="agent", timeout_sec=240
            )
            if not result.ok:
                raise RuntimeError(
                    f"Native lane preflight failed ({result.exit_code}): {result.stderr[-280:]}"
                )

            expected = {row["name"]: row["cli"] for row in environment.team_seats}
            check = (HERE / "client_health.py").read_text()
            checked = await environment.lane.exec(
                "python3 -c "
                + shlex.quote(check)
                + " "
                + shlex.quote(json.dumps(expected)),
                user="agent",
                timeout_sec=40,
            )
            if not checked.ok:
                raise RuntimeError("Could not verify the native clients")
            missing = json.loads(checked.stdout)
            if missing:
                raise RuntimeError(
                    "Native client checks failed: " + ", ".join(
                        f"{seat} ({reason})" for seat, reason in missing.items()
                    )
                )
            environment._ledger(event="native_cli_routes", members=sorted(expected))

    async def run(self, instruction, environment, context):
        if environment.preflight:
            from launch import export_to_hub
            from pipeline import configured
            from advance import schedule

            # Exercise the independent update in the throwaway world only. Record
            # real refs, never a launch, response, or graded action by any seat.
            watcher = configured(environment, self.logs_dir)
            environment.native_started = (
                time.monotonic() - environment.config["advance"]["delay"]
            )
            await schedule(environment, watcher, self.logs_dir, asyncio.Event())
            snapshots = await asyncio.to_thread(
                lambda: list(
                    watcher.snapshots(environment.team_id, include_opening=True)
                )
            )
            if not snapshots or any(
                row["api"] != row["head"] or row["main"] != row["base"]
                for row in snapshots
            ):
                raise RuntimeError("Git and PR state disagree in preflight")
            packets = dict(
                identity=[], coordination=[], validation=[], changes=snapshots
            )
            (self.logs_dir / "operator-projection.json").write_text(json.dumps(packets))
            await export_to_hub(environment, self.logs_dir, packets)
            context.metadata = {"preflight": True}
            return
        from launch import supervise

        await supervise(environment, self.logs_dir, context)
