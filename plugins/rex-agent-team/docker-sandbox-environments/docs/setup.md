# Setting up a Mac for lanes

This walkthrough covers Docker. For `LANE_CLOUD=se`, use [Sandbox service](../README.md#sandbox-service).

Every step you do once, in order, from a clean Mac to a running lane. Each has what it is for, the commands, and a check that shows it worked. Do the checks: a step that fails quietly shows up later as a lane that is up and billing but cannot copy its record, reach the proxy or push.

Run every command from `plugins/rex-agent-team/docker-sandbox-environments` in your clone, in a terminal that has the `rex` command ([step 1](#1-install-the-tools)).

| Step | For |
|---|---|
| [1. Install the tools](#1-install-the-tools) | Docker, `sbx`, Rex, `jq`, `gh`, Node |
| [2. Postgres on the Mac](#2-postgres-on-the-mac) | the Mac's copy of every lane's record |
| [3. GitHub](#3-github) | cloning, pushing and PRs from a lane |
| [4. Docker's cloud and its ssh](#4-dockers-cloud-and-its-ssh) | making a lane, and Rex and `./lane` reaching it |
| [5. Your settings](#5-your-settings-env) | `.env` |
| [6. Keys, or your own CLI API proxy](#6-keys-or-your-own-cli-api-proxy) | what lets the agents call a model |
| [7. Linear and other tools](#7-linear-and-other-tools) | tracker tools for every seat |
| [8. Hosts a lane may ssh to](#8-hosts-a-lane-may-ssh-to-optional) | optional: a build machine |
| [9. Browser sign-ins](#9-browser-sign-ins-optional) | optional: seats that check a signed-in site |
| [10. Build and upload the image](#10-build-and-upload-the-image) | the VM a lane starts from |
| [11. Start a lane and check it](#11-start-a-lane-and-check-it) | the first run |
| [12. Traces: live to an app, and to trace-to-skill](#12-traces-live-to-an-app-and-to-trace-to-skill-optional) | optional: watch every seat's steps as they happen, and refine the plugin from finished runs |

[Not checked yet](#not-checked-on-a-clean-mac) lists what has not been run on a clean machine.

## 1. Install the tools

You need an Apple silicon Mac and these, all on your `PATH`:

| Tool | For | Check |
|---|---|---|
| Docker (Docker Desktop or another engine) | `./build` makes the image with `docker build`, and `./lane upload` sends it with `docker save` | `docker info >/dev/null && echo ok` |
| Docker's [`sbx`](https://docs.docker.com/ai/sandboxes/) | makes and reaches lanes | `sbx version` |
| The [Rex](https://superlogical.com/rex) app and its `rex` command | you watch the seats in it, and `./lane` calls `rex` to add the lane as a host | `rex version` |
| Git | your clone of this repo, and `./build` packs the plugin with `git archive` | `git --version` |
| `jq` | `./lane` reads Docker's answers with it | `jq --version` |
| `gh`, the GitHub CLI | [step 3](#3-github) | `gh --version` |
| Node | the browser sign-ins of [step 9](#9-browser-sign-ins-optional) run through `npx` | `node --version` |
| Python 3.14 or newer | lock the lane list while two lanes start or end at once | `../scripts/with-python --version` |
| Postgres 18 | [step 2](#2-postgres-on-the-mac) | there |

With [Homebrew](https://brew.sh), which a clean Mac does not have: install it first as its page says, and check it with `brew --version`. Then:

```
brew install git jq gh node python@3.14
brew install --cask docker-desktop     # or your own Docker engine
brew install --cask docker/tap/sbx     # or the installer on Docker's page
```

Rex puts its own `rex` on the `PATH` of every terminal it opens, so run `./lane` in a Rex terminal. In another terminal, `rex` may be missing or an older copy ([Rex's PATH notes](https://www.superlogical.com/rex/docs/automate/cli#path)).

## 2. Postgres on the Mac

**What for.** A lane keeps its record (the board, comments and every message between seats) in Postgres inside the lane. The lane is deleted when it ends, so your Mac copies the record into its own Postgres, into the database `lanes`, as it changes: the Mac keeps one ssh connection open to each lane, on which the lane sends each change. That copy is also what the next lane of the same name starts its board from. `./lane` reads and writes it with `psql` and `createdb`, so a server has to run on this Mac, and both commands have to be on your `PATH`.

```
brew install postgresql@18 && brew link --force postgresql@18 && brew services start postgresql@18
```

Homebrew installs `postgresql@18` keg-only, so the `link` step is what puts `psql` and `createdb` on your `PATH`.

**Check:**

```
pg_isready                                   # <socket>:5432 - accepting connections
psql -XqAt -d postgres -c "show server_version"    # 18.x
```

**The `lanes` database.** You do not make it. `./lane up` runs `createdb lanes` and loads `sync/setup.sql` into it, and it is safe to run again. To keep it under another name, set `LANE_DB` in `.env`, and use that name in place of `lanes` in the checks here. After your first lane starts:

```
psql lanes -c "select name, vm, copied from lane"
```

It has one row per lane. If Postgres is down when a lane starts, `./lane up` stops after Docker made the lane and before its team starts: start Postgres, delete the half-made lane with `./lane rm <lane>` (say `y` when it asks to delete it anyway), and run `./lane up` again. If Postgres goes down while a lane runs, the Mac writes each failed copy to `sync/<lane>.log`, sends the notification `<lane> has not been copied for at least 10 minutes` if it stays down that long, and catches up once it is back.

**One database for every lane.** A lane on the sandbox service, or in a [plain Docker container](own-machine.md#plain-docker-containers), can work straight in your `lanes` database and have none of its own, so every team's rows are there as they are written, with nothing to run on your Mac. Its tables are in the schema `team`, and the table and views above read them together with the older lanes' copies.

1. Make the login, once. `./lane up` and `./lane build` give it its rights: to add and update the teams' rows, and to delete none:

   ```
   psql postgres -c "create role lanes_writer login password '<a long password of letters and digits>'"
   ```

2. Let your tailnet in with that password: add `host lanes lanes_writer 100.64.0.0/10 scram-sha-256` to `pg_hba.conf`, have `listen_addresses` cover the Mac's Tailscale address, and restart Postgres.
3. Put the address in `.env`: `LANES_DATABASE_URL=postgresql://lanes_writer:<password>@<your Mac's Tailscale IP>/lanes`. Every lane that `./lane up` starts on the service or in a plain Docker container gets it, outside the image and off the command line. `.env` is read by a shell, so the line can also take the address from another file.
4. Set `LANE_TAILNET` in `.env` if your sandboxes do not join your tailnet yet. A container reaches it through its machine.
5. A launch from the service's own page or a trigger does not pass through your Mac. For those, open Settings > Credentials > App keys for sandboxes there and save the same address as a key for yourself: the preset Custom, the name `LANES_DATABASE_URL`, the kind Plain, no hosts. `se sandbox secret` cannot save a plain key. Then run `LANE_CLOUD=se ./lane build`, which gives the saved key to every lane of the image. Run it again before you launch there with a newer plugin, and after you delete the key: the service refuses a launch whose key is gone.

A lane started under a name that was used before goes on with that name's last board, also where that lane had its own Postgres. While your Mac sleeps its teams wait: each command says `waiting for the database` and carries on when the Mac is back. Lanes in Docker's sandboxes (`sbx`) keep their own Postgres.

**The lane's own Postgres.** Without `LANES_DATABASE_URL`, `lane-start` makes one inside each lane: a Postgres cluster on port 5433, a database `rex_agent_team` and a role for the lane's user, with no password. The team's tickets and messages live there. There is nothing to set up. To check it from the Mac once a lane is up:

```
sbx --cloud exec <lane> bash -lc 'psql -XqAt "postgresql:///rex_agent_team?port=5433" -c "select count(*) from messages"'
```

It prints a number. The Mac's own server stays on port 5432 and is not the lane's.

## 3. GitHub

**What for.** A lane clones your repo, pushes branches and opens PRs as you. It never holds your token: `./secrets` ([step 6](#6-keys-or-your-own-cli-api-proxy)) sends your `gh` sign-in to Docker, whose proxy adds it to the lane's requests to GitHub, and the lane sees a stand-in.

```
gh auth login
```

Rights the account needs:

- Write access to `LANE_REPO`, to push branches and open PRs there.
- Read access to this plugin's own repo, the one `./build` records ([Plugin changes](starting.md#while-it-runs)). A lane without it still starts.
- The token needs the `repo` scope, which `gh auth login` grants by default. A repo whose PRs change `.github/workflows` may also need `workflow` (unverified).

**Check:**

```
gh auth status          # Logged in to github.com, with 'repo' among the token scopes
gh api repos/<owner>/<repo> --jq .permissions.push      # true
```

After `./secrets` ran, `sbx --cloud secret ls` lists a `github` secret ([step 6](#6-keys-or-your-own-cli-api-proxy)). Re-run `./secrets` after `gh auth login` again: the old token stays in Docker until then.

## 4. Docker's cloud and its ssh

**What for.** `sbx login` signs you in to Docker's cloud, where the lane VMs run. `sbx --cloud setup ssh` lets ssh reach them, which is how Rex opens a lane and how `./lane` copies its record, saves its logs and reaches its board. It goes over Docker's own gateway, so it needs no Tailscale and no open port.

```
sbx login
sbx --cloud setup ssh
```

`setup ssh` is marked experimental by `sbx`. It writes:

- One line, `Include ~/.ssh/sandboxes/config`, at the top of your `~/.ssh/config`.
- `~/.ssh/sandboxes/config`, with one `Match originalhost sbx_cloud` block. It sends every `<vm id>@sbx_cloud` address to the host `sbx_gateway` through `ProxyCommand sbx --cloud ssh-connect '%r' %h %p`, and names `~/.ssh/sandboxes/<vm id>/<vm id>` as the key and `<vm id>-cert.pub` as its certificate.

No key exists yet. `sbx --cloud ssh-connect` makes a new key and a short-lived certificate for a lane, in `~/.ssh/sandboxes/<vm id>/`, when something first connects to it, and makes them again when the certificate has run out. The `<vm id>` is Docker's id for the lane, which `./lane ls` shows. A new lane, even under an old name, has a new id and so a new address. A Mac that did not start a lane has neither the config nor the key, so it cannot open the lane the same way: run `sbx login` and `sbx --cloud setup ssh` on it too.

**Check:**

```
sbx --cloud ls                                              # lists your lanes (none yet is fine); an error means you are not signed in
head -1 ~/.ssh/config                                       # Include ~/.ssh/sandboxes/config
ssh -G anyid@sbx_cloud | grep -i '^proxycommand'            # the ProxyCommand through sbx --cloud ssh-connect
```

After your first lane starts, it has a row in `psql lanes -c "select name, copied from lane"`, whose `copied` time moves each time the team changes its record. A single `ssh <vm id>@sbx_cloud true` may fail with one of the errors below even then: they come and go, and `./lane` tries again.

**When ssh fails.** Every `./lane` step that touches a lane goes through this ssh. The Mac's copying runs in the background and writes to `sync/<lane>.log`. Real failures there look like this, with `<vm id>` standing for Docker's id of the lane:

| In the log | Means |
|---|---|
| `identity_sign: private key ~/.ssh/sandboxes/<vm id>/<vm id> contents do not match public`, then `<vm id>@sbx_gateway: Permission denied (publickey).` | The key and the certificate in that folder were not from the same pass of `ssh-connect`, so ssh refused them. Seen on every lane, for about 1 in 25 connections on one day. Cause not verified: it looks like `ssh-connect` making a new pair while another connection read the old one. The next connection usually works |
| `Connection timed out during banner exchange`, `error: dial gateway ssh.sandboxes-cloud.docker.com:22: ... i/o timeout` | The gateway did not answer in time. Your network, or Docker |
| `error: could not reach api.sandboxes-cloud.docker.com; a firewall or TLS-inspecting proxy may be dropping the connection`, or `issue ssh cert for "<vm id>": ... timeout` | `ssh-connect` could not get a certificate. Run `sbx --cloud diagnose`, which `sbx` suggests there |
| `error: init dispatcher: init cloud client: access token source: get Docker Hub access token: docker login service unavailable ...`, or `WARN: another sbx process is refreshing the Docker sign-in ...` | Docker's sign-in could not be refreshed. Wait, or run `sbx login` again |
| `lane: <lane> was NOT deleted: its session logs could not be copied` (or `its record could not be copied`) | One of the above hit the save of a finished lane, on each of its 5 tries 3 seconds apart. The lane stays up, still billing, and the Mac tries again every 5 minutes. `./lane rm <lane>` tries at once |

One failed connection is not a problem: the Mac connects again within 10 seconds, and the lane sends what was missed. A save or a copy whose connection does not connect tries again up to 4 times, 3 seconds apart. Worry when the log shows the same error for minutes, or when you get the notification `<lane> has not been copied for at least 10 minutes`. Then run `sbx --cloud ls` to see whether `sbx` itself works, and look in the [problems table](problems.md).

## 5. Your settings: `.env`

**What for.** One file for every setting, which git ignores. Only `LANE_REPO` and a way for the agents to call a model ([step 6](#6-keys-or-your-own-cli-api-proxy)) are needed. [`.env.example`](../.env.example) explains each setting.

```
cp .env.example .env && chmod 600 .env
```

Set `LANE_REPO=owner/my-repo`, and fill in the rest as the steps below say. Keep your app's own `.env` out of a lane: writing code and opening PRs needs only GitHub.

**Check:**

```
stat -f '%Sp' .env      # -rw-------
```

## 6. Keys, or your own CLI API proxy

**What for.** The agents in a lane have to reach a model. Choose one of these.

### Your keys

Put the keys for the models you use in `.env` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY`), then:

```
./secrets
```

It sends your GitHub sign-in and each key you set to Docker, on a pipe. Docker's proxy adds them to a lane's requests, so the agents see only stand-ins. A lane gets them when it is created, so do this before `./lane up`, and again when a key changes. The seats that take a login, not a key (`neon`, `helium` and `grok` in `.env.example`: Antigravity and Cursor's Grok) are left out by the `LANE_WITHOUT` line `.env.example` starts with. With the proxy below, take the ones you want off that line.

**Check:**

```
sbx --cloud secret ls         # a github row, and one for each key you set
```

### Your own CLI API proxy

Optional. A proxy that answers with your CLI logins, such as [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI), gives every agent one key and the lane no other login. The lane reaches it over [Tailscale](https://tailscale.com), by joining your tailnet with an auth key that is tagged `tag:lanes`. Make the access rule and the key as [Your own CLI API proxy](../README.md#your-own-cli-api-proxy) says, then set all three in `.env`:

```
LANE_PROXY=https://my-server.my-tailnet.ts.net:8317
LANE_PROXY_KEY=<a key the proxy gives its users>
LANE_TAILSCALE_KEY=tskey-auth-...
```

All three or none: `./lane up` stops before it makes a lane if one is missing or `LANE_PROXY` is not an address by the machine's full name. You still run `./secrets` for GitHub. With the proxy set, `./lane up` asks `local/secrets` for nothing.

**Check, on a running lane:**

```
sbx --cloud exec <lane> bash -lc 'echo "base=${ANTHROPIC_BASE_URL:+set} apikey=${ANTHROPIC_API_KEY:-unset}"; sudo tailscale status | head -3; grep "^base_url" /etc/codex/config.toml'
```

A seat goes through the proxy when this prints `base=set apikey=unset`, a Tailscale status with the proxy's machine as a peer, and a `base_url` that is your proxy's address, not `https://api.openai.com/v1`. Claude seats then call `ANTHROPIC_BASE_URL`, Codex reads `/etc/codex/config.toml`, and Pi, Antigravity and Grok are pointed at the proxy by `lane-proxy`. `lane-join: this lane cannot see <host>` and `invalid key` when a lane starts are in the [problems table](problems.md).

### Permission prompts

The agents run with their permission prompts off, so assume they use whatever they can read. That is why the table in [Keys](starting.md#keys) says which secrets a seat can read, and why your app's own `.env` stays out. [SECURITY.md](../../../../SECURITY.md) has the flags each CLI starts with. Nothing needs setting up for this.

## 7. Linear and other tools

**What for.** Every seat of a lane, whatever its CLI, gets the tools of the servers you connected on Docker's MCP page, through Docker's gateway. The gateway holds their sign-ins, so no seat is signed in to anything. The orchestrator reads its work from Linear, a project or issue you name when you start it, and writes its handoff there as a comment when it winds down. Seats can change things in Linear as well as read them. The board and handoffs are described in [Starting a lane](starting.md#while-it-runs) and [Ending a lane](ending.md).

1. Connect Linear once on the MCP page of Docker's site, agentic-platform.docker.com/mcp. Connect any other server you want there the same way.
2. Name the servers in `.env`. Docker adds them only when a lane is created, and a lane made without them never has them:
   ```
   LANE_MCP=linear            # or linear,notion; empty means no tracker tools; unset means linear
   ```

3. Optional, for evals: a copy of the board as each team found it, and one as it left it. Make a key in Linear under Settings, Account, Security & Access, with the Read permission only, and put it in `.env`. It stays on the Mac: no lane gets it.
   ```
   LANE_LINEAR_KEY=lin_api_...
   ```
   `./lane linear` copies the board now and prints what it copied, which also checks the key. From then on every `./lane up` and every save [keep one with the run](ending.md#the-linear-board).

**Check, on a running lane:**

```
sbx --cloud exec <lane> bash -lc 'lane-mcp --check; echo "exit $?"'
```

It prints `exit 0` and nothing else when each CLI in the lane has the `docker` server. A CLI without it, or Claude with a `docker` entry whose URL is not one, is named, as `lane-mcp: Codex seats have no tracker tools`. The orchestrator runs the same check as the run's setup check before any seat pushes. If a CLI is named, see the [problems table](problems.md).

## 8. Hosts a lane may ssh to (optional)

**What for.** Some steps run on a machine that is not the lane: an image build, or an infrastructure apply that needs your cloud's network. `LANE_SSH_HOSTS` names those hosts, as they are in this Mac's `~/.ssh/config`, so the team can run those steps itself.

```
LANE_SSH_HOSTS="build-box"
```

The Mac's own ssh has to reach each host with no prompt, by key (`./lane up` connects with `BatchMode`). For each host, `./lane up` makes a new key, adds it to the host's `~/.ssh/authorized_keys` marked `rex-lane-<vm id>`, sets it to stop being accepted an hour after Docker's 24 hours, and pipes it into the lane. Deleting the lane takes it off the host. Read the [keys table](starting.md#keys) before you list a host: a seat can do on it whatever its user can.

**Check, before the lane:**

```
ssh -o BatchMode=yes build-box true && echo ok
```

And on the running lane:

```
sbx --cloud exec <lane> bash -lc 'cat ~/.lane-hosts; ssh build-box true && echo ok'
```

`lane: could not put <lane>'s key on <host>, so the lane cannot reach it` when it starts means the first command fails on the Mac.

## 9. Browser sign-ins (optional)

**What for.** Every seat has a headless browser, `lane-browser`. It is built into the image ([step 10](#10-build-and-upload-the-image)), so there is nothing to install for it. It is signed in to nothing. A seat that checks a site behind a login (QA of a page, for example) needs the site's sign-in, which only you can make, because the site asks for two-factor approval. You make it once on this Mac, in a visible browser, and save it; `./lane up` puts it in each lane's home folder, and `./lane board` does for a lane that the site started.

Make one for each kind of user the site has (`admin`, `owner`, `user`):

```
mkdir -p local && chmod 700 local
PLAYWRIGHT_CLI_SESSION=admin npx -y @playwright/cli@0.1.25 open --headed https://<site>
PLAYWRIGHT_CLI_SESSION=admin npx -y @playwright/cli@0.1.25 state-save local/auth-admin.json
chmod 600 local/auth-admin.json
```

Sign in, finish the two-factor step in the window that opens, then run the save line. Repeat with `owner` and `local/auth-owner.json`, and `user` and `local/auth-user.json`. Any other `local/auth-<name>.json` (lowercase letters, digits and dashes after `auth-`) goes in too, such as two members of one organization. Each file is a live sign-in, and `state-save` makes it readable by every user of this Mac. The browser that `open` started writes it, not your shell, so a `umask` on the save line does not reach it: the `local/` folder, which only you can open, keeps it yours from the moment it is written, and the `chmod 600` keeps it yours wherever it is copied. [Browser](../README.md#your-settings) says how long a file lasts, who can use it, and `local/sign-in`.

If `open` says it has no browser, run `npx -y @playwright/cli@0.1.25 install-browser chromium` once (unverified on a clean Mac). The `local/` folder is ignored by git, so the files stay out of the repo. Never commit one.

**Check:**

```
ls -ld local                  # drwx------
ls -l local/auth-*.json       # -rw------- for each
```

`./lane up` then says of each whether it went in. On the running lane:

```
sbx --cloud exec <lane> bash -lc 'cat ~/.lane-sign-ins'
```

It lists `auth-admin`, `auth-owner` and `auth-user` for those that went in. To add one to a running lane, save it and run `./lane sign-in <lane> auth-owner`.

## 10. Build and upload the image

**What for.** The image is the VM a lane starts from: the five agent CLIs, Rex, Postgres, the headless browser, Bun and the plugin. `./build` makes it on this Mac with Docker, and `./lane upload` sends it to Docker's cloud at the size `LANE_CPUS` and `LANE_MEMORY` give (8 CPUs and 16 GB). Do both again after you change anything in `local/` or the plugin.

```
./build
./lane upload
```

`./build check` also opens the team once in the new image and prints every seat's screen, which shows a prompt that is waiting.

**Check:**

```
docker image ls lane            # lane:latest
sbx --cloud template ls         # a lane-<date>-<time> row, STATUS completed
```

## 11. Start a lane and check it

Now [start one](starting.md#start-one), and add it to the Rex app. Then check the parts that only show once a lane runs:

```
./lane ls                                          # the lane, running, and its Rex address and board link
psql lanes -c "select name, vm, copied from lane"  # step 2: its row, with a recent copied time
tail sync/<lane>.log                               # step 4: no ssh errors repeating
```

And the checks in [step 2](#2-postgres-on-the-mac) (the lane's Postgres), [6](#6-keys-or-your-own-cli-api-proxy) (the proxy), [7](#7-linear-and-other-tools) (tools), [8](#8-hosts-a-lane-may-ssh-to-optional) (hosts) and [9](#9-browser-sign-ins-optional) (sign-ins). A lane that runs bills credits until it ends, so end a test lane with `./lane rm <lane>`.

## 12. Traces: live to an app, and to trace-to-skill (optional)

**What for.** A saved lane has every seat's logs either way. This step sends them on, in two ways that share nothing, so you can have one, both or neither.

### Live, to a Standard Environments workflow

Each seat's steps show in the app while the team works, under the workflow, then the lane, then the run. You never name a run.

1. In the app, open Evaluations, Workflows, and select Create workflow. Name it after the team: one workflow holds all your lanes. Copy the key its setup panel makes, which is not shown again. A key made under Settings, API keys, opens no workflow.
2. Set all three in `.env`:
   ```
   LANE_WORKFLOW="Rex Agent Teams"
   LANE_WORKFLOW_URL=https://<site>/api/ge
   LANE_WORKFLOW_KEY=<the workflow's key>
   ```
3. Run `./secrets`, which gives the key to Docker's proxy, so a seat sees only a stand-in. Run it again when the key changes, and as `LANE_HOST=build-box ./secrets` for lanes on [your own machine](own-machine.md). A `local/secrets` of your own needs [one more line](starting.md#app-keys).
4. Start a lane. One that was already running stays untraced.

**Check:** `./lane up` does not say `will not be traced`, and once the team is at work the lane is under the workflow in the app. After it is saved, this prints an id and a run's name, not `null`:

```
jq '.workflow_id, .run' ~/.local/share/rex-lanes/<lane>/<run>/run.json
```

To trace nothing again, empty the three settings. What a lane sends when it ends is in [What is saved](ending.md#what-is-saved).

### To trace-to-skill, on this Mac

There is nothing to set in `.env`. Each saved lane adds a row to the `saved` table of the `lanes` database, which wakes a running trace-to-skill dashboard. There, add a workflow once, on the Workflows page:

| Field | Value |
|---|---|
| Folder of its runs | `~/.local/share/rex-lanes`, or your `LANE_SAVED` |
| Its project's se.toml | `plugins/rex-agent-team/se.toml` in your clone, by its full path |

Then set its Target and turn on the lanes to refine: a lane starts off. With another `LANE_DB`, start the dashboard with `TRACE_TO_SKILL_LANES_DSN=postgresql:///<that name>`. Its own guide, Set up a Rex team, has the rest.

**Check,** once a lane has been saved:

```
psql lanes -c "select lane, folder, saved_at from saved order by id desc limit 3"
```

## Not checked on a clean Mac

These steps come from the code and from the Mac this was written on, not from a fresh machine:

- The Homebrew install lines for Docker and `sbx`, and that each tool listed in step 1 is all a clean Mac lacks.
- That the `repo` scope is all `gh` needs, and whether `workflow` is needed to push a change to `.github/workflows`.
- That `npx @playwright/cli open --headed` runs on a Mac with no Playwright browser installed, and any macOS permission prompt it may bring. None has been recorded.
- That the Mac's notifications (`./lane` shows one when a lane is quiet or cannot be copied, through `osascript`) are allowed. If none appears, look at System Settings, Notifications, for the app that runs `./lane`.
- The cause of the `contents do not match public` ssh errors.
- The ssh check on a lane's `LANE_SSH_HOSTS` host, and the Tailscale rule for `tag:lanes`, as written here.
