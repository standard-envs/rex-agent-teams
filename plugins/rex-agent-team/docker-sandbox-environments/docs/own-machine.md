# Lanes on a machine of your own

A Linux machine of yours, or [a Mac](#on-a-mac), can run lanes in place of Docker's cloud. The image, the team, the board, the Rex app and the save are the same. Your Mac still starts each lane, copies its record and saves its traces. What differs:

| | Docker's cloud | Your machine |
|---|---|---|
| Cost | Credits, while it runs | None |
| Time limit | `LANE_TTL`, 24 hours at most | None: it runs until `lane-done` or `./lane rm` |
| Disk | 30 GB | Up to 60 GB, taken from the machine only as the lane fills it |
| When its machine restarts | Not your concern | The lane stops with it |
| Address | New for every lane | `<lane>.<machine>.lane-host`, the same for every lane of that name, known to a Mac that has run `./lane upload` for that machine |

Each lane is a VM with `LANE_CPUS` and `LANE_MEMORY` of that machine (8 CPUs and 16 GiB by default). It cannot see the machine's files.

## Set the machine up, once

It needs KVM (`/dev/kvm`), Docker, and an ssh sign-in from your Mac by key, under a name in the Mac's `~/.ssh/config`. The examples call it `build-box`.

1. On the machine, install `sbx` (Docker's package is `docker-sbx`) and sign in with your Docker account:
   ```
   sbx login
   ```
2. From the Mac, send it your keys and GitHub sign-in. Its `sbx` holds them, and the agents see only stand-ins:
   ```
   LANE_HOST=build-box ./secrets
   ```
3. From the Mac, connect Linear there. Open the link it prints; the sign-in answers on the port that this ssh carries. It is kept apart from the one on Docker's MCP page:
   ```
   ssh -L 8765:127.0.0.1:8765 build-box sbx mcp add linear --url https://mcp.linear.app/mcp --callback-port 8765
   ```
4. Send it the image. When its processor is not your Mac's, as with an Intel or AMD machine and Apple silicon, it needs one of its own, and this builds that one first when there is none or the Mac's is newer:
   ```
   LANE_HOST=build-box ./lane upload
   ```

`./lane upload` also sets up two things. On the machine it allows lanes all outgoing traffic, as Docker's cloud does, unless you chose a policy there already (`sbx policy init`). On the Mac it writes `~/.ssh/rex-lane-hosts`, and one `Include` line for it in `~/.ssh/config`, so that ssh, Rex and `./lane` know the address of a lane there.

**Check:**

```
ssh build-box sbx template ls          # a docker.io/library/lane row
ssh build-box sbx mcp ls               # linear, ready
ssh build-box sbx secret ls            # github, and one for each key
```

## Run lanes there

```
LANE_HOST=build-box ./lane up billing
```

It takes the same settings as a lane in the cloud, such as `LANE_HOST=build-box LANE_ROSTER=e LANE_RTK=true ./lane up billing` ([every command](commands.md)). The machine keeps an image of its own, so do step 4 again after a change to the plugin.

Put `LANE_HOST=build-box` in `.env` to make that the default; `LANE_HOST= ./lane up billing` then starts one in the cloud. Every other command (`show`, `board`, `sign-in`, `sync`, `rtk`, `rm`) finds the lane by its row in `lanes.csv`, and `./lane ls` lists the cloud and each machine. Use a name for one lane at a time, wherever it runs: the name is the board's.

Docker on your own machine stops a lane 30 seconds after the last connection to it ends. `./lane up` and `./lane sync` keep one open on the machine itself (`sbx exec <lane> sleep infinity`), so the team works on while your Mac sleeps. After the machine restarts, `./lane rm <lane>` starts the lane again to save it; its seats do not come back.

To look inside one: `ssh <lane>.build-box.lane-host`.

## On a Mac

`LANE_HOST=mac` is the Mac you type on. Nothing goes over ssh, and Apple silicon runs the image `./build` made for it as it is. It needs Docker Desktop, which `./build` uses too, and `sbx` signed in (`sbx login`). Then, once:

```
LANE_HOST=mac ./secrets                                  # your keys, and the one for live tracing
sbx mcp add linear --url https://mcp.linear.app/mcp      # opens the browser; not needed with LANE_MCP=
LANE_HOST=mac ./lane upload                              # the image; again after a change to the plugin
```

and for each lane:

```
LANE_HOST=mac ./lane up billing
```

Another Mac of yours is a machine like any other, by its name in `~/.ssh/config`: `LANE_HOST=my-other-mac`. macOS keeps Docker's sign-in from an ssh session, so on that Mac's own screen run `sbx login` once, and `sbx ls` after each restart: it starts Docker's service, which then answers over ssh. `./secrets` and `./lane up` then ask for that Mac's login password, so run them in a terminal: Docker keeps its sign-in and your keys in the Keychain, which macOS locks to ssh. They ask again 10 minutes after the last use. A `local/secrets` of your own that calls `ssh` itself needs `-S ~/.ssh/lane-my-other-mac` on it, to use the same connection. The name `mac` is always the one you type on.

- **Memory:** each lane is a VM of its own, outside Docker Desktop, so Docker Desktop's memory limit does not apply to it. It takes up to `LANE_MEMORY` (16 GiB by default) from the Mac. On a Mac with 16 GB, start a smaller one with fewer seats: `LANE_HOST=mac LANE_MEMORY=10240 LANE_WITHOUT=grok,helium,luna ./lane up billing`.
- **Sleep:** a lane stops working while its Mac sleeps, and goes on when it wakes. Keep the Mac on power and awake for a long run: `caffeinate -s`.

## Plain Docker containers

`LANE_RUNTIME=docker` runs lanes as regular Docker containers (`rex-lane-<lane>`) on your Linux machines or Macs without `sbx`. Existing `sbx` cloud and `LANE_HOST` lanes stay untouched and can run side by side on the same machine.

What differs from `sbx`:

- **Multi-arch image:** built from Ubuntu 26.04 (`portable-base.dockerfile` + `lane.dockerfile`) via `./build-portable --push` or `.github/workflows/build-lane-image.yml` and published to `LANE_PORTABLE_IMAGE` (`ghcr.io/standard-envs/rex-agent-teams:latest` by default) for both `linux/amd64` and `linux/arm64`. Each publish also tags an immutable `sha-<12>` image, so you can pin `LANE_PORTABLE_IMAGE=ghcr.io/standard-envs/rex-agent-teams:sha-<12>` (or `@sha256:<digest>`) in `.env` to reproduce or roll back a run.
- **Fast deploys and `local/` overlays:** `LANE_RUNTIME=docker LANE_HOST=build-box ./lane upload` pulls the host's native architecture directly from GHCR and, when `local/{home,bin,etc,plugins}` has files on your Mac, builds a small local overlay image (`<LANE_IMAGE>-docker:latest`) on the host without pushing `local/` to any registry.
- **No `sbx` proxy or Keychain unlock:** containers reach Rex and `./lane` via `sshd -i` over `docker exec` at `<lane>.<machine>.lane-docker` (authenticated with `~/.ssh/rex-lane-docker`, opening no host ports). Models use `LANE_PROXY` or the API keys in `.env`, and MCP uses `LANE_MCP_URL`.
- **Your keys stay beside the lane, not in it:** a second container, `rex-keys-<lane>`, holds your GitHub sign-in (`gh auth token`), `LANE_WORKFLOW_KEY`, `LANE_MCP_KEY`, `LANE_SLACK_TOKEN` and the keys that `LANE_APP_KEYS` names in its memory, as Docker's own proxy does for a sandbox. The lane gets made-up ones and sends its HTTPS through that container, which puts the real key on a request only where it belongs: GitHub's on `github.com`, `api.github.com` and `uploads.github.com`, the workflow's on that workflow's own addresses, the MCP key on `LANE_MCP_URL`, Slack's on the four calls the lane's [`slack` tab](../../docs/slack.md) makes. It opens only the traffic to those sites, and the rest passes as the lane encrypted it. An agent can still use GitHub through it while the lane runs, with every right your sign-in has. `./lane rm` deletes it with the lane. A restart of it, or of Docker, empties its memory, and the lane then has no GitHub until it is started again. It is [mitmproxy](https://mitmproxy.org), pinned, with [`lane-keys.py`](../lane-keys.py).
- **Still readable in the lane:** `LANE_PROXY_KEY`, as in every lane, and without `LANE_PROXY` the model keys from `.env`.
- **The machine's folders, if you share them:** a lane sees none of the machine's files. `LANE_MOUNTS="/home/me /mnt/data"` gives it those folders, at the same paths, and every seat can then read, change and delete what is in them, sign-ins included. A lane's user has id 1000 and `sudo`, so on a Linux machine whose user has id 1000 too, new files are that user's. The folders are chosen when the lane starts.

```
# Pull the multi-arch image and layer any local/ files onto a Linux box or second Mac:
LANE_RUNTIME=docker LANE_HOST=build-box ./lane upload
LANE_RUNTIME=docker LANE_HOST=my-other-mac ./lane upload

# Start lanes there (or on this Mac with LANE_HOST=mac or omitted):
LANE_RUNTIME=docker LANE_HOST=build-box ./lane up billing
LANE_RUNTIME=docker LANE_HOST=my-other-mac ./lane up qa
```

Every follow-up command (`./lane show`, `board`, `sign-in`, `sync`, `rtk`, `rm`) reads the `*.lane-docker` row in `lanes.csv` automatically without setting `LANE_RUNTIME=docker`, and `./lane ls` lists cloud `sbx`, own-machine `sbx`, and Docker lanes together. To open a shell inside one: `ssh <lane>.<machine>.lane-docker`.
