# Every lane command

Run these on your Mac, in `plugins/rex-agent-team/docker-sandbox-environments` of your clone. In the examples, `billing` is a lane and `build-box` is a Linux machine of yours. A Mac that has never run a lane needs [the setup](setup.md) first, and a Linux machine needs [its own](own-machine.md).

## Sandbox service

Follow [service setup](../README.md#sandbox-service) first. Keep `LANE_CLOUD=se` for each command. `LANE_CLOUD=se ./lane build` builds without launching. `./lane upload` does the same with this setting.

Run `LANE_CLOUD=se ./lane up billing owner/repo` to build and start a new lane with an empty board. If you get `billing-2`, use that name in `LANE_CLOUD=se ./lane show billing-2`, `board`, `sync`, `rtk`, `sign-in` and `rm`. `LANE_CLOUD=se ./lane ls` lists names, states and IDs. Confirming `rm` requests a service save and deletion.

The remaining examples use Docker, the default.

## Start a lane

```
./lane up billing                        # in Docker's cloud, on the repo in LANE_REPO, with roster A
./lane up billing owner/other-repo       # on another repo
LANE_HOST=build-box ./lane up billing    # on your Linux machine (sbx): no credits, no time limit
LANE_RUNTIME=docker LANE_HOST=build-box ./lane up billing
                                         # on your Linux machine or Mac as a plain Docker container (no sbx)
LANE_ROSTER=e ./lane up billing          # every seat on Claude
LANE_RTK=true ./lane up billing          # with rtk on every seat
```

Settings go in front of `./lane`, together and in any order:

```
LANE_HOST=build-box LANE_ROSTER=e LANE_RTK=true ./lane up billing
```

To build, upload and start in one line, put `&&` between the commands and the settings right before the one they are for:

```
./build && ./lane upload && LANE_ROSTER=e LANE_RTK=true ./lane up billing
```

Name a lane after its board, in letters, digits and `-`: it goes on with the board of the last lane of that name. When it is up, open it in Rex and [start the team](starting.md#start-one).

### Settings for one lane

| In front of `./lane up` | What it does |
|---|---|
| `LANE_HOST=build-box` | Runs the lane on [a machine of yours](own-machine.md) |
| `LANE_HOST=mac` | Runs the lane on [this Mac](own-machine.md#on-a-mac) |
| `LANE_RUNTIME=docker` | Runs the lane as a [plain Docker container](own-machine.md#plain-docker-containers) without `sbx` (default host `mac`) |
| `LANE_ROSTER=b`, `c`, `d` or `e` | Picks [another team](#rosters) |
| `LANE_RTK=true`, or `LANE_RTK=opus,terra` for some seats | Turns on [rtk](../../README.md#cloud-lane), which shortens the shell output a seat reads |
| `LANE_WITHOUT=neon,grok` | Leaves those seats out, by [name](settings.md#seat-names). `astra,terra,luna` is every Codex seat |
| `LANE_PROMPT="/rex-agent-team:start-team here's an issue: <url>"` | Sends the orchestrator its first message once the team is open. An Antigravity one has [its own name](starting.md) for that command |
| `LANE_TTL=8h` | Stops the lane sooner than the default 23h50m. In the cloud only |

Each can go in `.env` instead, as the default for every lane. The command line wins over `.env`, also when it is empty: `LANE_HOST= ./lane up billing` starts one in the cloud, and `LANE_ROSTER= ./lane up billing` one with roster A. [Every setting](settings.md) has the rest.

### Rosters

| `LANE_ROSTER` | The team |
|---|---|
| not set | Roster A: an orchestrator on Claude, seats on every CLI |
| `b` | Roster A's seats, with an orchestrator on Gemini (Antigravity) |
| `c` | Roster A's seats, with an orchestrator on Codex |
| `d` | Roster A's seats, with an orchestrator on Grok (Cursor) |
| `e` | Every seat on Claude |
| `curve` | Ten seats on every CLI, with an orchestrator on Gemini |
| `rungless` | The seats of `curve` on no rung: the orchestrator picks who takes what |
| `control-pane` | Ten seats on no rung, two of them on Terra to test pages, with an orchestrator on Gemini |
| `harbor` | Eight seats on every CLI, on no rung, with an orchestrator on Gemini |
| `front-end` | The seats of `harbor`, with [impeccable](starting.md#a-design-skill-for-a-front-end-team) |
| `gemini` | Ten seats, four of them on Gemini, with an orchestrator on Claude |
| `gemini-codex` | Nine seats and none on Claude, with an orchestrator on Gemini |
| `gemini-only` | Six seats and none on Claude or Codex, with an orchestrator on Gemini |
| `astra-gemini` | Nine seats and none on Claude, with an orchestrator on Codex |
| `astra-opus` | Nine seats, with an orchestrator on Codex |
| `smoke` | Five small seats on no rung, to try a lane out |

[Rosters](starting.md#rosters) has the models and efforts of A to E, and each other one's are in its file in `rosters/`. For one of your own, save `rosters/<name>.json` and use `LANE_ROSTER=<name>`.

## Look at a lane

| Command | What it does |
|---|---|
| `./lane ls` | Lists what is running, in the cloud and on your machines, with each lane's Rex address and board link |
| `./lane show billing` | Prints the address to paste into the Rex app |
| `./lane board billing` | Opens the board in your browser, and prints the address of the [live view](starting.md#while-it-runs) of its seats' browsers |
| `./lane rtk billing` | Shows what rtk has saved each seat so far |
| `./lane linear` | [Copies the Linear board](ending.md#the-linear-board) as it stands now, for an eval to start from. `./lane up` and the save do it for each lane by themselves |
| `./watch billing` | Mirrors the orchestrator in a Rex terminal on the Mac, for a phone that reaches only the Mac's Rex. |
| `tail sync/billing.log` | Shows how the copying of its record, or its save, is going |
| `sbx --cloud exec -it billing bash` | Opens a shell in a cloud lane |
| `ssh billing.build-box.lane-host` | Opens a shell in an `sbx` lane on your machine |
| `ssh billing.build-box.lane-docker` | Opens a shell in a plain Docker lane on your machine |

## Change a running lane

| Command | What it does |
|---|---|
| `./lane sign-in billing auth-owner` | Hands it one [browser sign-in](setup.md#9-browser-sign-ins-optional) saved in `local/` |
| `./lane sync billing` | Copies its record to this Mac again, after a restart of the Mac |
| `sbx --cloud ttl billing` | Shows when Docker stops it |
| `sbx --cloud ttl +1h billing` | Gives it an hour more, up to 24 hours from when it was made |

A running lane keeps the image it started with. To put a newer Claude Code in one, run this in a shell of the lane, with the version you want:

```
curl -fsSL https://claude.ai/install.sh | bash -s <version>
```

Then restart each Claude seat: `/exit` in its pane, up-arrow to its launch line, and add `--resume <session id>`. `/model <model id>` moves a seat to another model. The install lines for the other CLIs are in [`lane.dockerfile`](../lane.dockerfile).

## End a lane

A finished team ends its own lane. To end one yourself:

```
./lane rm billing
```

Answer `y` to have every seat wind down first, `now` to stop at once, or `N` to leave it running. Either way the Mac [saves it](ending.md) before it deletes anything. The traces go to `~/.local/share/rex-lanes/billing/`, one folder for each run.

## After you change something

| You changed | Run |
|---|---|
| A file in `rosters/`, or a setting in `.env` that `./lane up` reads | Nothing: the next lane has it |
| The plugin: its skills, scripts, or roster A in `lineups/mac-roster.json` | Commit it, then `./build && ./lane upload`. The image takes the last commit |
| `bin/`, `home/`, `etc/` or `lane.dockerfile` here, or your own files over them in `local/` | `./build && ./lane upload` |
| `LANE_CPUS` or `LANE_MEMORY` | `./lane upload` for the cloud. A lane on your machine takes them at `./lane up` |
| A key in `.env`, or `local/secrets` | `./secrets` |

The cloud and each machine keep their own image and their own keys, so do the same for a machine you use:

```
./build && LANE_HOST=build-box ./lane upload    # its image
LANE_HOST=build-box ./secrets                   # its keys
```

The upload builds the image for an Intel or AMD machine itself, whenever yours is newer. To build only that one, put `LANE_PLATFORM=linux/amd64` in front of `./build`.

For plain Docker lanes (`LANE_RUNTIME=docker`), `./build-portable` builds locally as `lane:portable` (add `--with-local` to test `local/` locally), `./build-portable --push` publishes a clean multi-arch `linux/amd64,linux/arm64` image to `LANE_PORTABLE_IMAGE` (add `--cache-ref <ref>` to reuse/update a BuildKit registry cache tag, and `--source <https-url>` when pushing a verified public repo to publish `plugin_repo` and `org.opencontainers.image.source`), and `LANE_RUNTIME=docker LANE_HOST=build-box ./lane upload` pulls it on the target machine and layers any `local/` files there.

`./build check` also opens the team once in the new image and prints every seat's screen.

## Teams that are not lanes

The Mac, Linux server, issue lanes and alert triage teams have their own launchers: [Start a team](../../../../README.md#start-a-team).
