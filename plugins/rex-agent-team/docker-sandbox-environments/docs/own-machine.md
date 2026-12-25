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
