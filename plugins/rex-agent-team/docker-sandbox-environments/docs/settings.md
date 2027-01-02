# Every setting

Each setting is an environment variable. Put one in `.env` for every lane, or in front of a command for that one time:

```
LANE_WITHOUT=astra,terra,luna LANE_RTK=true ./lane up billing
```

The command line wins over `.env`, also when it is empty: `LANE_HOST= ./lane up billing` starts a lane in the cloud. The Anthropic, OpenAI and DeepSeek keys are the exception: `./secrets` takes them from `.env` only. [`.env.example`](../.env.example) is the file to copy, and [every command](commands.md) has the settings in use.

## Which lane, and who is in it

Read by `./lane up`. The [sandbox service](../README.md#sandbox-service) uses the staged manifest for size, access and MCP. Docker host, runtime, image and proxy instructions apply to Docker lanes; live tracing applies to both, with the sandbox-service difference under [Live tracing](#live-tracing). Both modes validate `LANE_IMAGE`, `LANE_RUNTIME` and `LANE_HOST` before selecting the provider.

| Setting | What it does | Not set |
|---|---|---|
| `LANE_CLOUD` | Choose `docker` or `se` (sandbox service). Any other nonempty value stops `./lane` before dispatch. Keep the same setting for later commands | `docker` |
| `LANE_HOST` | Where the lane runs: a machine's name in `~/.ssh/config`, or `mac` for [this Mac](own-machine.md#on-a-mac). `./secrets` and `./lane upload` go there too | Docker's cloud (`mac` when `LANE_RUNTIME=docker`) |
| `LANE_RUNTIME` | `sbx` for Docker sandboxes (cloud or `LANE_HOST`), or `docker` for [plain Docker containers](own-machine.md#plain-docker-containers) without `sbx` | `sbx` |
| `LANE_ROSTER` | [The team](commands.md#rosters): the name of a file in `rosters/`, such as `b` or `harbor` | Roster A |
| `LANE_WITHOUT` | Seats to leave out, by [name](#seat-names), with commas: `neon,grok` | Every seat |
| `LANE_RTK` | [rtk](../../README.md#cloud-lane), which shortens the shell output a seat reads: `true`, or some seats, `opus,terra` | Off |
| `LANE_REPO` | The repo to work in, as `owner/name`. `./lane up billing owner/other` wins over it | You name it each time |
| `LANE_MCP` | Tools for every seat on `sbx`, such as `linear,notion`. Empty (`LANE_MCP=`) is none. On the sandbox service, the servers this lane gets of those you connected there, such as `linear,cloudflare`; empty keeps the manifest's | `linear` |
| `LANE_MCP_URL` | MCP gateway address for `LANE_RUNTIME=docker`, such as `https://dev.standardenvs.com/api/mcp` | None |
| `LANE_MCP_KEY` | The key for `LANE_MCP_URL`, which is then `https://`. It is added [beside the lane](own-machine.md#plain-docker-containers), so no agent can read it. Keep it in `.env` | None |
| `LANE_APP_KEYS` | Plain Docker lanes: keys of your app's own services, as `NAME=host[/path][,host...]` with spaces between keys. Each is added [beside the lane](own-machine.md#plain-docker-containers) and only at those addresses, so no agent can read it. Set the key itself by its name in `.env`. `sbx` lanes take theirs from [`local/secrets`](starting.md#app-keys), and the sandbox service from its credentials page | None |
| `LANE_MOUNTS` | Plain Docker lanes: [folders of the machine](own-machine.md#plain-docker-containers) that the lane reads and writes, by their full paths with spaces between them: `LANE_MOUNTS="/home/me /mnt/data"`. Docker's options go after a colon, such as `/mnt/data:ro` | None: a lane sees no files of the machine |
| `LANE_SLACK_TOKEN` | The bot token of [your Slack app](../../docs/slack.md), through which a lane's orchestrator asks you what it is blocked on you for. No agent can read it: a plain Docker lane has it added [beside it](own-machine.md#plain-docker-containers), `sbx` and the sandbox service add it themselves once you [sent it there](../../docs/slack.md#set-up-once). Keep it in `.env` | Questions show on the board only |
| `LANE_SLACK_USER` | Your member ID in that Slack (`U...`). Questions mention it, and only its replies go back to the lane. Both are needed | Questions show on the board only |
| `LANE_TTL` | Cloud time limit. For `se`, use hours and minutes such as `8h`, `90m` or `1h30m` | `23h50m` |
| `LANE_PROMPT` | The orchestrator's first message, sent once the team is open: `"/rex-agent-team:start-team here's an issue: <url>"`, or plain words | It waits for you to start the run |
| `LANE_SETUP` | A command to run in the fresh clone before the team opens: `"make install"` | Only the tools the repo pins are set up |
| `LANE_REVIEW` | The command that reviews a ticket's work before its first push | The team's own review |
| `LANE_SSH_HOSTS` | Machines the lane may ssh to, with spaces: `"build-box other-box"` | None |

### Seat names

For `LANE_WITHOUT` and `LANE_RTK`. `LANE_RTK` also takes a tab, such as `agent3`.

| CLI | Rosters A to D |
|---|---|
| Claude Code | `opus`, `sonnet`, `haiku` |
| Codex | `astra`, `terra`, `luna` |
| Antigravity | `neon`, `helium` |
| Cursor | `grok` |
| Pi | `deepseek` |

So a team with no Codex is `LANE_WITHOUT=astra,terra,luna`. It leaves out seats, never the orchestrator, so not with roster C, whose orchestrator is on Codex. Roster E is all Claude, and its names are in [`rosters/e.json`](../rosters/e.json).

## Its size and image

| Setting | What it does | Not set | Read by |
|---|---|---|---|
| `LANE_CPUS` | CPUs for each lane | `8` | `./lane upload` for the cloud, `./lane up` on your own machine |
| `LANE_MEMORY` | Memory for each lane, in MiB | `16384` | The same |
| `LANE_IMAGE` | The image's name. Two projects need two | `lane` | `./build`, `./build-portable`, `./lane upload`, `./lane up` |
| `LANE_TAILNET` | Tailnet name to request in the sandbox service manifest | No tailnet requested | `./build stage` |
| `LANE_PORTABLE_IMAGE` | Multi-arch image for `LANE_RUNTIME=docker` and `./build-portable --push`. Pin to `:sha-<12>` (published alongside `:latest`) or `@sha256:<digest>` for reproducible runs or rollbacks | `ghcr.io/standard-envs/rex-agent-teams:latest` | `./build-portable`, `./lane upload`, `./lane up` |
| `LANE_PLATFORM` | Builds for [another processor](../README.md#other-processors): `linux/amd64` (or comma-separated for `./build-portable --push`) | This Mac's own (`linux/amd64,linux/arm64` on `--push`) | `./build`, `./build-portable` |

## Keys

Put these in `.env`, not in front of a command, where your shell's history would keep them. [Keys](starting.md#keys) says which of them an agent can read. After a change to one that `./secrets` reads, run it again for each place lanes run.

| Setting | What it is for | Read by |
|---|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` | The Claude, Codex and DeepSeek seats, without a proxy | `./secrets` |
| `LANE_PROXY`, `LANE_PROXY_KEY`, `LANE_TAILSCALE_KEY` | [Your own CLI API proxy](../README.md#your-own-cli-api-proxy) in their place. All three or none | `./lane up` |
| `LANE_LINEAR_KEY` | Keeps [a copy of the Linear board](ending.md#the-linear-board) with each run. Not set: no copy | `./lane up`, `./lane linear`, the save |

## Live tracing

[How to set it up](setup.md#live-to-a-standard-environments-workflow). On Docker lanes all three of `LANE_WORKFLOW`, `LANE_WORKFLOW_URL` and `LANE_WORKFLOW_KEY` are set, or none. On `LANE_CLOUD=se`, set `LANE_WORKFLOW` to a name or UUID, or `LANE_WORKFLOW_ID` to a UUID: `./build stage` resolves a name with `LANE_WORKFLOW_URL` and `LANE_WORKFLOW_KEY` from `.env` and bakes only the UUID into the staged image as `SE_WORKFLOW_ID`; the key never enters the stage or image, and an unresolved name fails the build. Unset on `se`, the lane uses the setup's workflow. Changing the choice needs a new `LANE_CLOUD=se ./lane build` or `up`, and a host image that supports the override.

| Setting | What it is | Read by |
|---|---|---|
| `LANE_WORKFLOW` | The workflow's name in the app, in quotes: `"Rex Agent Teams"`, or its UUID. `LANE_WORKFLOW_ID` is its older name, and still works | `./lane up` (Docker), `./build stage` and `./lane up` (`se`), `./secrets` (Docker) |
| `LANE_WORKFLOW_URL` | The app's API address; on `se` used to resolve a name into a UUID | `./lane up`, `./secrets`, the save |
| `LANE_WORKFLOW_KEY` | A key mapped to that workflow. Keep it in `.env` too; on `se` it is used only to resolve a name and is never baked into the image | `./secrets`, `./lane up`, `./build stage` (name lookup only), the save |

To start one Docker lane without tracing, empty all three: `LANE_WORKFLOW= LANE_WORKFLOW_URL= LANE_WORKFLOW_KEY= ./lane up billing`. With the older name in `.env`, empty that too: `LANE_WORKFLOW_ID=`. On `LANE_CLOUD=se`, emptying `LANE_WORKFLOW` and `LANE_WORKFLOW_ID` returns the lane to the setup's workflow.

## On this Mac

| Setting | What it does | Not set |
|---|---|---|
| `LANE_SAVED` | Where a finished lane's logs go | `~/.local/share/rex-lanes` |
| `LANE_IDLE` | Seconds of quiet before the Mac notifies you and nudges a started team once | `1200` |
| `LANE_DB` | The Postgres database with every lane's board and messages | `lanes` |
| `LANES_DATABASE_URL` | The address of that database, for a lane on the sandbox service or in a plain Docker container to [work straight in it](setup.md) | The lane has its own, and the Mac copies it |
| `LANE_LIST` | The list of the lanes this Mac started | `lanes.csv`, beside `./lane` |
| `LANE_CONVERT` | A command that turns a folder of session logs into ATIF, run once a lane is saved | None |

## Teams that are not lanes

The Mac, Linux server, issue lanes and alert triage teams have settings of their own: [Settings](../../../../README.md#settings).

## Not settings

The scripts and seats pass each other more names, such as `TEAM_RUN`, `TEAM_SEAT`, `LANE_ROOT` and `LANE_ROSTER_JSON`. They set these themselves, so leave them alone.
