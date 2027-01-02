# Cloud lanes

Choose the [sandbox service](#sandbox-service) with `LANE_CLOUD=se`. The Docker instructions on this page use the default, `LANE_CLOUD=docker`.

A lane is one VM in Docker's cloud (8 CPUs and 16 GB, unless you say otherwise) with one repo in it and the whole agent team open in Rex. The size is fixed when you `./lane upload`, and `./lane up` warns when a lane is smaller than `.env` asks for. The agents don't run on your Mac: you watch their terminals in its Rex app, and it keeps a copy of their record. When the team is finished, it ends its own lane, and your Mac keeps the logs. **A running lane spends Docker credits, working or not.**

```
./lane up <lane> [owner/repo]     # start one, in about a minute; prints the address to open in Rex
                                  # name it after its board: it goes on with the board of the last lane of that name
LANE_HOST=build-box LANE_ROSTER=e LANE_RTK=true ./lane up <lane>
                                  # the same on a Linux machine of yours, every seat on Claude, with rtk
./lane board <lane>               # open its board in your browser
./lane ls                         # what is running; lanes.csv keeps each lane's ssh address and board link
./lane rm <lane>                  # ask all seats to wind down (y) or stop now (now), then save, check and delete
```

- **[Every command](docs/commands.md)**, ready to copy: starting a lane each way, the rosters, looking at one, ending it, and what to run after a change
- **[Every setting](docs/settings.md)**: each environment variable, what it does, and what you get without it
- [Setting up a Mac](docs/setup.md): every first-time step, in order, each with a check that it worked
- [Starting a lane](docs/starting.md): opening a lane in Rex, who can read your keys, changing the image
- [Lanes on a machine of your own](docs/own-machine.md): running them on a Linux machine in place of Docker's cloud
- [Ending a lane](docs/ending.md): how a lane ends, what is saved and where
- [Fixing problems](docs/problems.md): what you see, why, and what to do

The Mac locks the stable file `lanes.csv.lock` beside the list while it checks the VM and replaces the rows. Leave it in place. An interrupted writer releases its lock when it exits.

## Sandbox service

On your Mac, use a clone of this repo and run the commands from `plugins/rex-agent-team/docker-sandbox-environments`. Have `se`, SSH, Git, `jq`, Rex and [local Postgres](docs/setup.md#2-postgres-on-the-mac) available. Once per Mac, replace the example API base below with yours and enter your API key at the prompt.

```
se auth --url https://example.org/api/ge
se sandbox setup ssh
```

The [manifest](sandbox.se.toml) requests `GITHUB`, `ANTHROPIC_PROXY` and Linear MCP. Set up that access on the service. Use `LANE_TAILNET` to request a tailnet by name. Use `LANE_MCP` to name the MCP servers one lane gets, such as `LANE_MCP=linear,cloudflare`. With `LANE_SLACK_TOKEN` and `LANE_SLACK_USER` set it also requests the secret `TEAM_SLACK_TOKEN`, so [save that on the service](../docs/slack.md#set-up-once) first. The launcher skips Docker's `./secrets`, proxy checks and `lane-join`. The staged build takes your scripts in `local/bin/`, such as `lane-setup` and `lane-review`, and leaves out the rest of `local/`. Keep secrets out of those scripts, setup commands and roster files.

Set `LANE_CLOUD=se` in `.env` or put it before each command. Builds and launches can cost money.

```
LANE_CLOUD=se ./lane up billing owner/repo
LANE_CLOUD=se ./lane ls
```

`up` uses `LANE_REPO` when you omit `owner/repo`. It stages the context with `./build stage` and calls `se sandbox create`, which builds the image and starts the sandbox. For a build alone use `LANE_CLOUD=se ./lane build` or `LANE_CLOUD=se ./lane upload`. Both use `se sandbox build`.

The service traces each lane into a workflow of its own, named after the setup, with no `LANE_WORKFLOW` to set ([how](docs/starting.md)). An image built before this was added starts untraced lanes: `up` builds a new one, and a setup you launch from the service's page needs `LANE_CLOUD=se ./lane build` once.

A launch from the service, by hand or by a trigger, can give the orchestrator its first prompt. Start the prompt with the start-team command and the orchestrator runs it, as if you had typed it in its pane: `/rex-agent-team:start-team <your task>` for Claude Code, `/rex-agent-team-cmd-start-team <your task>` for Antigravity.

A trigger's **Command** box takes the settings a terminal does, in front of `lane-start`, and they win over the ones the image was built with. `LANE_ROSTER` picks the team, by the name of a file that was in your `rosters/` when the image was built, and the trigger's **Name** is the lane's:

```
LANE_ROSTER=b lane-start {name} # $SE_PROMPT
```

The box starts with the roster of the last `LANE_CLOUD=se ./lane up` or `./lane build`. Without `LANE_ROSTER` the lane starts roster A. The settings that work there are `LANE_ROSTER`, `LANE_RTK`, `LANE_WITHOUT`, `LANE_SETUP` and `LANE_REVIEW`. The rest, such as `LANE_MCP`, belong to the image or the setup.

`up` also opens the lane on your Mac, which a launch from the service cannot do. Once its page says it is running, open it yourself, with its name in place of `billing`:

```
LANE_CLOUD=se ./lane show billing
LANE_CLOUD=se ./lane board billing
```

`show` adds the lane to Rex and prints the address to paste there. `board` opens its board in your browser and keeps a copy of its record on your Mac. `board` and `sync` also send the lane any saved browser sign-in it does not have yet, so one that the site started gets them too, and tell its orchestrator. `LANE_CLOUD=se ./lane sign-in billing auth-admin` sends one again, or a new one. A lane started this way has no key for `LANE_SSH_HOSTS`.

Use the returned name, such as `billing-2`, for later commands. If the list shows two sandboxes with that name, `./lane` cannot look one up by name. In Rex, choose **Add Remote Host** and paste the printed `ssh://<id>.sandbox` address. Open the lane and give the orchestrator your task. The team starts with an empty board because the launcher skips the previous board and unpushed work. After creation, `up` needs an SSH address to continue and tries to send available browser sign-ins.

After reading the sandbox name and ID, `up` prints commands to restart copying or request a save and deletion. A failed Rex host registration or sign-in list transfer prints a warning and lets setup continue. If setup fails, check `se sandbox ls` before starting another lane. The first one may still be billing.

For `LANE_SSH_HOSTS`, the follower tries to remove the sandbox key from the configured hosts when the sandbox ID disappears from the list or its state is `ended`, `failed` or `deleted`. It leaves the key in place on a stop so the sandbox can resume. The grant requests a 25-hour expiry in case cleanup misses it.

The Mac copies the record to Postgres. If the first copy fails during `up` and the service still lists that ID as `running`, the follower retries the copy. The board may still be starting. To restart the copy on a running lane, run `LANE_CLOUD=se ./lane sync billing-2`. Before each stream connection the follower checks the sandbox ID and state. It retries a failed lookup and exits when a successful list omits the ID or shows a state other than `running`. A manual SSH connection can wake a stopped sandbox.

`LANE_TTL` defaults to `23h50m` (1430 minutes). With the shipped manifest, a personal launch requests a stop at timeout. A stopped sandbox still costs money. On normal completion, `lane-done` records a note and calls `/opt/se/se-done` if executable. The follower asks macOS to notify you when it sees a new completion timestamp. Check `se sandbox ls` even if you see that notice. The signal asks the service to run the finish command and save `.lane-save.tgz` before deletion.

Once the service has that file, the follower brings it to your Mac and checks it as it does a Docker lane's. The run is then in `~/.local/share/rex-lanes/<lane>/` with its session logs and [`run.json`](docs/ending.md#what-is-saved), and trace-to-skill is told of it. It asks every 5 minutes for a day, as the service can take that long. This needs the follower, which `show` does not start and `board` does. For a lane that ended without one, run `LANE_CLOUD=se ./lane follow <lane> <sandbox id>`. A lane that reached its time limit is only stopped, so it has no save: end it with `./lane rm`, then run that command. `unpushed.tar`, which the service makes of work not on GitHub, stays there (`se sandbox files <sandbox id> --download <folder>`).

To request a save and deletion yourself, run `LANE_CLOUD=se ./lane rm billing-2`. Answer `y` to ask seats on a running sandbox to wind down first, `now` to skip the wait, or `N` to cancel. The launcher rechecks the name and requests removal by the original sandbox ID. If the name check or removal fails after wind-down, the launcher tries to cancel that shutdown request when it can confirm the original ID is still running. Check the service for the result and saved files.

## Set up, once per Mac

You need an Apple silicon Mac, a git clone of this repo, and the tools in [step 1 of the setup guide](docs/setup.md#1-install-the-tools). Run everything from this folder, `plugins/rex-agent-team/docker-sandbox-environments`, in the clone, in a Rex terminal: an installed plugin's folder is replaced at each update, and your keys in it would go too.

[Setting up a Mac for lanes](docs/setup.md) has each step in order: what it is for, the commands, and a check that shows it worked. In short:

1. Install Git, Docker, `sbx`, Rex and its `rex` command, `jq`, `gh`, Node and Python 3.14 or newer.
2. Run Postgres 18 on the Mac. `./lane` makes the `lanes` database in it (`LANE_DB`); each lane has its own Postgres on port 5433, unless it [works straight in that one](docs/setup.md) (`LANES_DATABASE_URL`, on the sandbox service).
3. Sign in to GitHub with `gh auth login`.
4. Sign in to Docker and let SSH reach its cloud. The second command adds one `Include` line to `~/.ssh/config`.
   ```
   sbx login
   sbx --cloud setup ssh
   ```
5. Make your settings file, `.env`, and fill it in. The [next section](#your-settings) says what goes in it.
   ```
   cp .env.example .env && chmod 600 .env
   ```
6. Give lanes your keys, or set up [your own CLI API proxy](#your-own-cli-api-proxy). A lane gets them only when it is created, so do this first.
   ```
   ./secrets
   ```
7. Connect Linear on Docker's MCP page, and set `LANE_MCP=linear`.
8. Optional: `LANE_SSH_HOSTS` for a build machine, and a saved browser sign-in for each kind of user a site has.
9. Build the image and upload it.
   ```
   ./build
   ./lane upload
   ```

Then [start one](docs/starting.md#start-one).

## Your settings

Everything about your build is in `.env`, which git ignores. Only `LANE_REPO` and a key for each model you use are needed. [`.env.example`](.env.example) explains every setting.

**A quiet lane:** your Mac stays connected to a running lane, however quiet, so it keeps billing and a late `lane-done` still ends it. It holds one ssh connection to each lane, on which the lane sends its record's changes as they happen (`sync/stream.sh`), and connects again when that connection drops. A save or a copy whose ssh connection does not connect tries again up to 4 times, 3 seconds apart: Docker's sbx makes a certificate for each connection, and about 1 in 25 fail on it (`identity_sign` in `sync/<lane>.log`). `lane-done` takes no arguments; with any, `--help` included, it only prints its usage. Before it signals the end it runs `lane-commits end`, which records where the repo ended (GitHub's default branch and the lane's clone); `lane-start` recorded where it started, right after the pull. The save puts both in the run's `run.json` as `commits` (see [Ending a lane](docs/ending.md)). It also refuses, and lists why, while `board left` names anything: a ticket still taken, a started ticket with no handoff. A PR still open does not stop it once its ticket has a handoff. At the [manual shutdown prompt](docs/ending.md#ending-one-yourself), `now` starts the save even with work left.

After `LANE_IDLE` seconds of quiet (1200 by default), your Mac notifies you. If the current run has a board event or comment from someone other than a helper, it also nudges the orchestrator via `team send --when-idle`. Another nudge waits for new activity in that run. Carried history and helper messages do not restart the clock. Your Mac also shows a notification when the lane's minder records a seat's model as down, the orchestrator's included, since a lane whose orchestrator is down may still look busy. If everything waits on you, the orchestrator ends the lane five hours after its last question to you.

**How long a lane lives.** Docker stops a lane after `LANE_TTL` (23h50m by default) and ends it after 24 hours. With an hour left before the earlier deadline, the Mac tells a started team once to wrap up and run `lane-done`. If the team has yet to start, the Mac notifies you instead. On the sandbox service, the service gives the notice an hour before the stop, and `se-on-warning` in the lane passes it to the orchestrator with the same request, so it needs no Mac. When a lane ends, each pane it can read is saved as HTML in `lane-saved/panes/` (see [Ending a lane](docs/ending.md)).

| To choose | Set |
|---|---|
| The GitHub repo a lane clones | `LANE_REPO=owner/my-repo` |
| What to run in the fresh clone, after `lane-ready` | `LANE_SETUP="make install"` |
| How a ticket is reviewed before its first push | `LANE_REVIEW="make review"` |
| Which agents to leave out | `LANE_WITHOUT=neon,helium,grok` |
| rtk on every seat, or on some for a comparison ([plugin README](../README.md)); `./lane rtk <lane>` shows what it saved | `LANE_RTK=true` or `LANE_RTK=opus,terra` |
| Another roster for one lane: the orchestrator on Neon (B), GPT-6.3 Astra (C) or Grok 4.7 (D), or every seat on Claude (E) | `LANE_ROSTER=b`, `c`, `d` or `e` ([rosters](docs/starting.md#rosters)), or [any other](docs/commands.md) by name |
| A design skill with a checker, for a front-end team | `"impeccable": true` in its roster file ([how](docs/starting.md#a-design-skill-for-a-front-end-team)) |
| A machine of yours that runs lanes in place of Docker's cloud, free and with no time limit ([setup](docs/own-machine.md)) | `LANE_HOST=build-box`, by its name in your `~/.ssh/config`, or `LANE_HOST=mac` for this Mac. For another Mac, `./secrets` and `./lane up` ask for its login password |
| Plain Docker containers without `sbx`, using a multi-arch image (`./build-portable`, [setup](docs/own-machine.md#plain-docker-containers)) | `LANE_RUNTIME=docker` (with `LANE_HOST=build-box` or `mac`, optional `LANE_PORTABLE_IMAGE`, `LANE_MCP_URL`, `LANE_MCP_KEY`) |
| The image for Intel or AMD machines ([other processors](#other-processors)) | `LANE_HOST=build-box ./lane upload` builds it when it is missing or older; `LANE_PLATFORM=linux/amd64 ./build` does by hand |
| Your API keys | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` |
| Live tracing of each lane as one workflow run | `LANE_WORKFLOW` (its name), `LANE_WORKFLOW_URL`, `LANE_WORKFLOW_KEY` (all three or none; `./secrets` sends the key) |
| Your own CLI API proxy | `LANE_PROXY`, `LANE_PROXY_KEY`, `LANE_TAILSCALE_KEY` ([below](#your-own-cli-api-proxy)) |
| Tools every seat has, whatever its CLI, once connected at agentic-platform.docker.com/mcp | `LANE_MCP=linear,notion` ([Linear](docs/starting.md#while-it-runs)) |
| A copy of the Linear board with each run, as its team found it and as it left it, for evals; `./lane linear` takes one at any time ([what it holds](docs/ending.md#the-linear-board)) | `LANE_LINEAR_KEY`, a Linear API key that can read |
| Hosts the team may ssh to, such as a build machine on the proxy's network | `LANE_SSH_HOSTS="build-box"`, by their names in your `~/.ssh/config` ([keys](docs/starting.md#keys)) |

GitHub needs no setting: `./secrets` uses your `gh` sign-in. Nor does Linear's sign-in: connect it once on Docker's MCP page and put `LANE_MCP=linear` in `.env` (empty means no tracker tools). The sign-in stays in Docker's MCP gateway, and `lane-start` gives the gateway to every seat's CLI. A CLI that refuses it is named and the lane still starts. A template built before this needs `./build && ./lane upload`.

**Python:** the team's own scripts need 3.14, which Docker's image has. If your repo has a `uv.lock`, its code runs on the version it asks for, which `uv` installs.

### Other processors

`./build` makes the `sbx` image for the machine it runs on. `LANE_PLATFORM=linux/amd64 ./build`, or `LANE_PLATFORM=linux/amd64 ./build check`, makes it for Intel and AMD, tagged `<LANE_IMAGE>:linux-amd64` (`lane:linux-amd64` by default). `./lane upload` sends `<LANE_IMAGE>:latest` to Docker's cloud, so this one goes only to a [machine of your own](docs/own-machine.md) with that processor. An upload to such a machine builds it first when there is none or `<LANE_IMAGE>:latest` is newer, so `./build && LANE_HOST=build-box ./lane upload` is enough after a change. When Docker Desktop emulates AMD64 with Rosetta, the image's updated `tar` cannot make nested folders: the build borrows the `tar` that Ubuntu release shipped with for its installs and takes it off again, so such an unpack still fails inside a running emulated image. `LANE_PLATFORM=linux/amd64 ./build` has passed on a real AMD machine, where no `tar` is borrowed. Not tried: `./build check` there, a real Intel machine, and an emulated build without Rosetta.

For plain Docker containers (`LANE_RUNTIME=docker`), `./build-portable` builds the multi-arch image directly on Ubuntu 26.04 (`portable-base.dockerfile` + `lane.dockerfile`) with `docker buildx`: `./build-portable` loads `lane:portable` for this processor, `./build-portable --push` publishes `linux/amd64,linux/arm64` to `LANE_PORTABLE_IMAGE` (`ghcr.io/standard-envs/rex-agent-teams:latest` by default) without `local/` (pass `--source <https-url>` to opt into publishing repo metadata on a push), and GitHub Actions (`.github/workflows/build-lane-image.yml`) builds both architectures natively without emulation.

### Lane disk space

The launcher gives the sampler the active run path once the roster is ready.
Every 15 seconds the lane checks free space on `/`. Below 3 GiB it warns the lead once per run, retrying failed
delivery. The warning lists the six largest folders in `$HOME/.cache`, the repos' `.worktrees` and `/tmp`, with their sizes. A reading of at least 4 GiB resets the warning. Defer heavy jobs while owners remove clean merged
worktrees (`board worktree-rm <ID>`) and finished scratch (`board scratch-rm <ID>`). Confirm cleanup and check `df -Pk /` before resuming.

### The repo's pre-push hook

A lane clones the repo and runs `lane-ready` so the hook has what it needs for a seat's first push. Run `lane-ready` in each new worktree, a companion repo's too, to prepare its own dependencies and hook; `board note --worktree` says when git will not run the hook a worktree ships. Run `lane-ready --check` to report what is still missing offline, without installing tools or running checkout setup scripts. The command exits 1 if preparation is incomplete. `lane-ready --help` prints its usage. The run's `setup_check` runs it, after `lane-mcp --check` (which names each CLI whose seats have no tracker tools) on a lane with an MCP gateway.

- `lane-ready` prepares Node from `.nvmrc` (an exact version, a major or an alias such as `lts/*`), mise from `mise.toml` and Python packages in each worktree's `.venv` from `uv.lock`. It configures Git's relative `.githooks` path when the checkout provides a pre-push hook and Git resolves hooks elsewhere.
- The image includes `file`, `fd-find`, `ripgrep` and `lsof`, which the board uses to see the servers a seat left up. Rex shells add mise shims last on PATH so already installed project tools are available without replacing earlier commands or running an installer at shell startup.
- The lane image ships Bun. To require an exact release, use `x.y.z` in the root `.bun-version` or `bun@x.y.z` in a tracked `package.json`'s `packageManager`. All Bun pins in one checkout must agree. `lane-ready` reuses a matching Bun on PATH or installs the pinned release into the lane user's `~/.local` prefix. Run it again when switching to a checkout with a different pin.
- Older checkouts that pin pnpm in `packageManager` still get Corepack's pnpm shim and their pinned releases. A single pnpm version becomes Corepack's default so `pnpm --dir web` works from the root. For an unpinned pnpm tool, bootstrap uses the pnpm on PATH or enables Corepack's default if the command is missing. pnpm's offline verification can refresh its ignored verification timestamp.
- A tracked `setup.sh` beside `package.json` and `bun.lock` or `pnpm-lock.yaml` prepares a tool. If both locks exist, an explicit pnpm pin selects pnpm. Otherwise the Bun lock selects Bun. Setup runs with bash when the first line names it, via the script itself when executable, and via `sh` otherwise. The commands run by `lane-ready` have the lane's token, key, secret, password and credential variables removed. `LANE_SETUP` and `lane-setup` run afterward with them.
- Without a setup script, a tracked regular `package.json` and sibling tracked regular `pnpm-lock.yaml` use the same lock selection. The workspace root owns its members. On a failed offline check, preparation runs `pnpm install --frozen-lockfile` and checks again. `lane-ready --check` only verifies. Standalone folders whose `node_modules` is not ignored by an enclosing ignore source (including nested folders ignored only by their own `.gitignore`) are left alone.
- A tracked regular `package.json` with a sibling tracked regular `package-lock.json`, and no setup script, `pnpm-lock.yaml` or `bun.lock`, gets `npm ci` when npm's own record of the install (`node_modules/.package-lock.json`) is missing or older than the lockfile, reporting `npm ci` stderr directly if installation fails. `lane-ready --check` only verifies. A folder whose `node_modules` is not ignored by an enclosing ignore source (including a nested folder ignored only by its own `.gitignore`) is left alone: the repo installs nothing there.
- Bun tool checks compare `node_modules/.bun-install-receipt.json` with the exact bytes of `package.json`, `bun.lock` and the tool's optional `bunfig.toml`. They read the installed names and versions of required direct dependencies and dev dependencies, including exact pins. Transitive package installation and integrity belong to the tool's setup. A compatible setup can write the JSON receipt after installation with `schema: 1`, lowercase SHA-256 strings in `manifest` and `lock`, the configuration hash or `null` in `config`, and `packages` mapping required dependency keys to installed `name` and `version`. Bootstrap records the receipt after a successful setup and clears it after a failed refresh. pnpm tools use pnpm 10's offline `verify-deps-before-run`. Older pnpm releases are reported as unable to verify an install.

**Browser:** every agent has a headless one, `lane-browser`. You can watch them all live, and click in them, in the lane's [live view](docs/starting.md#while-it-runs). It is signed in to nothing until you hand it your own sign-ins, one admin, one owner and one ordinary user, which the brief tells every seat to load. On your Mac, sign in to the site in a visible browser (with its two-factor step) and save it, once for each user:

```
PLAYWRIGHT_CLI_SESSION=admin npx -y @playwright/cli@0.1.25 open --headed https://<site>
PLAYWRIGHT_CLI_SESSION=admin npx -y @playwright/cli@0.1.25 state-save local/auth-admin.json
```

The same with `owner` and `local/auth-owner.json`, and with `user` and `local/auth-user.json`: open each, sign in, then save it. QA of owner-only pages needs the owner one. `./lane up` says of each whether it went in, or that it has none (and QA that needs it will block), and the lane lists those it has in `$HOME/.lane-sign-ins`. To add one to a running lane, save it, then `./lane sign-in <lane> auth-owner`: it goes in the same way, and the orchestrator is told. `./lane up` and `./lane sign-in` also say when the file they send holds no sign-in, which happens when it was saved before the login finished. Any other name works too, such as two members of one organization: `./lane sign-in <lane> auth-<name>` takes any one saved as `local/auth-<name>.json` (lowercase letters, digits and dashes), and `./lane up` hands in every one saved there. `local/` stays out of git. Every `./lane up` puts each in the lane's home folder, readable by its user alone, before any seat starts; they never go in the image. Each file is a live session that any seat can use, and some sites tie a session to the machine or address that made it. A lane's save never takes them. Lanes that start from one saved file share its session, and a site that accepts each refresh token once signs out every other copy, yours included, the first time one lane refreshes. To give each lane a session of its own, write an executable `local/sign-in` ([Making it yours](docs/starting.md#making-it-yours)): it runs on your Mac, so the password it signs in with never goes into a lane.

**App keys.** For plain Docker lanes (`LANE_RUNTIME=docker`), set [`LANE_APP_KEYS`](docs/settings.md) to each key's name and the only addresses it works at. For `sbx` lanes, use [local/secrets](docs/starting.md#app-keys) to give Docker’s proxy keys for services such as Stripe or Linear’s upload host. `./lane up` lists their variables and hosts in `$HOME/.lane-keys`. With `LANE_PROXY`, `lane-proxy` takes its own names out of that list (the Anthropic and Claude keys it unsets, and DeepSeek's and Gemini's, which it gives the proxy's key), and sets `DEEPSEEK_BASE_URL` to the proxy's address. A `local/secrets` that replaces `./secrets` also needs the one line shown there that sources `secrets-workflow` for live workflow tracing.

**Plugin repo:** `./build` records where this plugin comes from (its clone's `origin`, any login in the address left out), with the plugin's commit (`plugin_commit`) and its folder there (`plugin_path`), and each lane clones that repo too, so a seat can see whether a fault in the plugin is fixed already. A lane that cannot clone it says why as it starts, and the team starts anyway. One whose plugin is behind the clone prints one line with the number of commits. Before that, `./lane upload` says when the image was built without the plugin's newest commits, and `./lane up` when the plugin on your Mac has commits newer than the upload ([more](docs/starting.md#making-it-yours)).

**Context:** Claude Code and Pi seats compact their conversation at about 400k tokens and Antigravity seats at 800k, not near the end of a 1M window. Claude Code reads `autoCompactWindow` in `home/.claude/settings.json`, Pi reads `compaction.modelOverrides` in `home/.pi/agent/settings.json`, and Antigravity reads `AGY_CLI_AUTO_COMPACT_OVERRIDE` from the image. Codex compacts on its own, earlier. Grok 4.7 seats compact at 85% of a 500k window, which `bin/lane-proxy` writes into each of their model tables; `/context-window` cannot switch it there. A change reaches lanes made after `./build` and `./lane upload`; a lane already running keeps its image.

**Second AI:** it runs inside the lane, on the lane's own Claude login (your proxy, when the lane uses one), and what it calls out is part of the record your Mac copies. See [A second AI checks every seat](../../../README.md#a-second-ai-checks-every-seat).

## Your own CLI API proxy

Optional. If you run a proxy that answers with your CLI logins, such as [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI), lanes can call it over [Tailscale](https://tailscale.com). Every agent then uses it, with its one key, and the lane gets no other model key or login. GitHub still comes from Docker, which `./secrets` gives your `gh` sign-in. It has to answer every model in the roster. Antigravity calls it as the Gemini API, so its models get a `gemini-api://` name in the lane.

1. In Tailscale's [access controls](https://login.tailscale.com/admin/acls), make a tag for lanes and let it reach only the proxy:
   ```
   "tagOwners": {"tag:lanes": ["autogroup:admin"]},
   "grants": [
     {"src": ["autogroup:member"], "dst": ["*"], "ip": ["*"]},
     {"src": ["tag:lanes"], "dst": ["<the proxy's Tailscale IP>"], "ip": ["tcp:8317"]},
   ],
   ```
   **Take out the rule Tailscale starts you with**, from `*` to `*`. With it, an agent in a lane can reach every machine you have. If other machines of yours have tags, give those their own rules.
2. Make an [auth key](https://login.tailscale.com/admin/settings/keys): **Reusable**, **Ephemeral**, and tagged `tag:lanes`. It lasts 90 days at most.
3. Put all three in `.env`:
   ```
   LANE_PROXY=https://my-server.my-tailnet.ts.net:8317
   LANE_PROXY_KEY=<a key the proxy gives its users>
   LANE_TAILSCALE_KEY=tskey-auth-...
   ```

Every new lane uses them. `lane-join` puts the lane on the network, and `lane-tailscaled` starts Tailscale again whenever it stops. A lane has no network device of its own, so Tailscale runs in userspace: `lane-relay` serves the proxy's port on the lane itself, where the proxy's name points, and ssh to each host in `LANE_SSH_HOSTS` goes through Tailscale's SOCKS5 port. That is why `LANE_PROXY` names the machine, not its IP. Its state is kept in `/run/tailscale/tailscaled.state` in the lane, so it joins again with no key; the key being Ephemeral is what makes Tailscale forget a lane that is gone. To stop, empty `LANE_PROXY`. A lane that is already running keeps its access until you end it. An image from before this needs a new `./build && ./lane upload`.
