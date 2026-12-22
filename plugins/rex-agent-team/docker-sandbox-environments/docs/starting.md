# Starting a lane

First, the [one-time setup](../README.md#set-up-once-per-mac), step by step in [Setting up a Mac for lanes](setup.md).

## Start one

```
./lane up billing                    # the repo in LANE_REPO
./lane up billing owner/other-repo   # or another one
```

Name a lane after its board. The name is the team's, so a lane starts with the board of the last lane of that name as your Mac saved it: its tickets, report cards, notes, comments, messages and logbook, before any seat starts. Seats, their sessions and `lane-done` start fresh. A name is letters, digits, `.`, `_` and `-`. A lane from an image built before this was the team `lane` whatever its name, so the first lane of a name on a new image starts with an empty board.

Then, in the Rex app:

1. Press **Shift-Cmd-P**, choose **Add Remote Host…** and paste the `ssh://` address it printed. A new lane has a new address, even under an old name.
2. Press **Cmd-K** and choose the lane.
3. In the `orchestrator` pane, type `/rex-agent-team:start-team here's an issue: <url>`.

You can connect while `./lane up` is still working: it starts Rex first, then clones the repo, installs its tools and opens the seats.

This goes over Docker's own SSH. It needs no Tailscale and no open port. Do not publish a lane's Rex port: anyone who reaches it can run anything in the lane.

## Rosters

Roster A is the image's own, `lineups/mac-roster.json`, and every lane uses it unless told otherwise. Each file in `rosters/` on your Mac goes over roster A for one lane, field by field, so it can be only another orchestrator, or a seat list of its own. Change one whenever you like; it needs no new build. As shipped, B, C and D keep roster A's seats, and E keeps its orchestrator:

| Roster | Orchestrator | Start a lane with it |
| --- | --- | --- |
| A | Claude Code, Opus 5.6 at high effort | `./lane up <name>` |
| B (`rosters/b.json`) | Antigravity, Gemini 4 Neon at high effort | `LANE_ROSTER=b ./lane up <name>` |
| C (`rosters/c.json`) | Codex, GPT-6.3 Astra at high effort | `LANE_ROSTER=c ./lane up <name>` |
| D (`rosters/d.json`) | Cursor, Grok 4.7 at high effort | `LANE_ROSTER=d ./lane up <name>` |
| E (`rosters/e.json`), every seat on Claude Code | Claude Code, Opus 5.6 at high effort | `LANE_ROSTER=e ./lane up <name>` |

Roster E's ten seats, by [rung](../../docs/tiering.md):

| Rung | Seats |
| --- | --- |
| XHIGH | three Opus 5.6 at xhigh effort |
| HIGH | two Opus 5.6 at high effort |
| MEDIUM | three Sonnet 5.6 at xhigh effort |
| LOW | Haiku 5.5 at xhigh effort, and another at max |

With one model family, a review there goes to another seat but never to another family.

A roster with seats of its own gives each its own `model_window`, and `rungs` that list those names, as `rosters/e.json` does. A lane on an image built before `lane-start` read them starts those seats on no rung, so any seat may take any ticket: `./build && ./lane upload` first.

The board is still the lane's name, so every roster shares one board, its report cards and its notes: switch between them from one lane to the next. A board runs in one lane at a time, as each lane starts from the Mac's copy of the last. Give a roster a lane name of its own and it gets its own VM, board database and clone; give it an existing name and it shares that board. With `LANE_PROXY`, an Antigravity or Grok orchestrator goes through your proxy as the seats do.

The image installs the plugin into Antigravity (`agy plugin install`), which makes each command a skill, so in an Antigravity orchestrator's pane start it with:

```
/rex-agent-team-cmd-start-team here's an issue: <url>
```

Type `/` there to see the plugin's other commands and skills. A seat's message to it waits while it works, and the minder sends it once it is idle.

## While it runs

**The record** is a Postgres database inside the lane: the board, its comments, and every message between seats. `./lane up` copies it into the Mac's own Postgres, the database `lanes`, as it changes: the Mac keeps one connection open to the lane, which looks for changes every 2 seconds and sends only those. After a Mac restart or a pause, `./lane sync <lane>` starts that again. To read it:

```
psql lanes -c "select utc, sender, seat, text from messages join newest using (lane, vm) where lane = 'billing' order by n"
```

`logbook`, `comments` and `events` read the same way. A lane's name comes back, so `vm` tells two lanes of one name apart. Each holds the rows it carried in as well as its own, so `newest`, the latest lane of each name, gives the board's whole history once.

**The board** is a live page. `./lane board <lane>` opens it through a tunnel only your Mac can use. A comment there reaches the seat on that ticket.

**The orchestrator on a phone:** `./watch <lane>` in a Rex terminal on the Mac mirrors the orchestrator's screen, for a phone that reaches only the Mac's Rex. Any key lets you write to it.

**Linear:** connect it once on the MCP page of Docker's site (agentic-platform.docker.com/mcp). Every seat of the lane then has its tools with no sign-in, whatever its CLI (Claude, Codex, Antigravity, Grok, pi). They can change things in Linear as well as read them. Docker adds these servers only when a lane is created, so first put `LANE_MCP=linear` in `.env`, or `LANE_MCP=linear,notion` for more than one.

**The setup check:** the orchestrator runs it once before any seat pushes. It names each CLI whose seats have no tracker tools (`lane-mcp --check`, on a lane with an MCP gateway) and what the repo's pre-push hook still lacks (`lane-ready --check`), and fails if either finds a gap.

**Plugin changes:** the lane clones this plugin's own repo, the one `./build` recorded ([Plugin repo](../README.md)), and at wind-down the team opens the run's agreed plugin changes there as a PR for you to merge. The lane's GitHub sign-in needs push access to that repo. A clone that fails is named (`lane-start: no clone of the plugin repo ...`), the lane still starts, and the changes go in the handoff instead.

## How long it lasts

Docker stops a lane `LANE_TTL` after it was made (default 23 hours 50 minutes, the longest it allows), busy or not, and ends it 24 hours after its creation whatever happens. Your Mac being connected does not put either off. `LANE_TTL=2h ./lane up ...` sets a shorter limit, `sbx --cloud ttl <lane>` shows when it stops, and `sbx --cloud ttl +1h <lane>` gives a running lane more time.

With an hour left before Docker’s reported expiry or the 24-hour limit, whichever comes first, the Mac checks that the lane is still running and the deadline still applies. It asks the orchestrator once to finish or park open tickets, push, write the handoff and run `lane-done`. If you start the team during that last hour, it gets the warning when it starts. A marker in `sync/` records who received the warning so a restart does not repeat it.

After 20 minutes of quiet (`LANE_IDLE`, in seconds), the Mac notifies you and nudges the orchestrator via `team send --when-idle`. A receipt in `sync/` keeps a restart from sending the nudge again while it waits for the message to appear in the record. New activity starts another quiet spell.

Both warnings go to you alone until the newest run has a board event or comment from someone other than `minder`, `checker`, `pr-queue` or `board`. Activity from these helpers and the history of earlier runs do not reset the idle clock.

A stopped lane keeps its disk, and any connection wakes it, billing again. A Rex window left open on it may do that. So to stop paying, [end it](ending.md).

## Keys

| | How a lane gets it | Can an agent in the lane read it? |
|---|---|---|
| GitHub, and the keys in `.env` | Docker's proxy adds it to each request | No, it sees a stand-in |
| `LANE_WORKFLOW_KEY`, sent by `./secrets` to the host of `LANE_WORKFLOW_URL` | Docker's proxy adds it to each request; one key serves every lane on that host | No, it sees a stand-in |
| A key your own `local/secrets` sends with `sbx --cloud secret set-custom` (see [App keys](#app-keys)) | Docker's proxy adds it to each request to its hosts; `$HOME/.lane-keys` names its variable and hosts | No, it sees a stand-in |
| Whatever your own `local/secrets` prints with `--lane` | `./lane up` pipes it in, into `~/.lane-env` | Yes, until the lane is deleted |
| `LANE_PROXY_KEY` | The same | Yes, until the lane is deleted |
| `LANE_TAILSCALE_KEY` | `./lane up` pipes it in, to join the network | It is not kept, but a seat can use the network |
| An ssh key for each host in `LANE_SSH_HOSTS` | `./lane up` makes a new one, adds it to the host's `authorized_keys` (marked `rex-lane-<vm id>`) through your own ssh, and pipes it in. The lane's brief tells the team that steps run on those hosts, such as image builds and infrastructure applies, are theirs | Yes, and a seat can do on the host whatever its user can. Saving and deleting the lane, `./lane rm`, or Docker deleting it at 24 hours takes the key off the host |

Seats run with permission prompts off, so assume they use whatever they can read. Keep your app's own `.env` out of a lane: writing code and opening PRs needs only GitHub. Never save a lane as an image.

Antigravity and Grok have no key in `.env`, so `LANE_WITHOUT` there leaves their seats out. To use them, take them off that list and use your own CLI API proxy. With `LANE_PROXY` set, `./lane up` asks `local/secrets` for nothing: no agent needs a login of its own, and GitHub comes from Docker, which `./secrets` gives your `gh` sign-in.

### App keys

A ticket that calls a service of your app, such as Stripe's test mode, needs that service's key. Give it to Docker, not to the lane, from your own `local/secrets`: a bash script that runs in place of `./secrets`. Give it the `put` function from the top of `./secrets`, and for each key a line like this one, which reads the key from where you keep it:

```
put STRIPE_SECRET_KEY "$(sed -nE 's/^STRIPE_SECRET_KEY=//p' ~/<app>/.env)" set-custom --env STRIPE_SECRET_KEY --host api.stripe.com --value-stdin
put LINEAR_API_KEY "${LINEAR_API_KEY:?set LINEAR_API_KEY on the Mac}" set-custom --env LINEAR_API_KEY --host uploads.linear.app --value-stdin
```

For live workflow tracing, add this block, which sends the key only when all three settings are in this folder's `.env` (which `local/secrets` does not source itself), to the host of `LANE_WORKFLOW_URL`:

```
workflow_id=$(. "$(dirname "$0")/../.env"; printf %s "${LANE_WORKFLOW_ID-}")
workflow_url=$(. "$(dirname "$0")/../.env"; printf %s "${LANE_WORKFLOW_URL-}")
workflow_key=$(. "$(dirname "$0")/../.env"; printf %s "${LANE_WORKFLOW_KEY-}")
if [[ -n $workflow_id || -n $workflow_url || -n $workflow_key ]]; then
    [[ -n $workflow_id && -n $workflow_url && -n $workflow_key ]] ||
        { echo "secrets: LANE_WORKFLOW_ID, LANE_WORKFLOW_URL and LANE_WORKFLOW_KEY must all be set, or none" >&2; exit 1; }
    workflow_host=${workflow_url#*://}
    workflow_host=${workflow_host%%/*}
    workflow_host=${workflow_host##*@}
    workflow_host=${workflow_host%%:*}
    [[ -n $workflow_host ]] || { echo "secrets: LANE_WORKFLOW_KEY needs LANE_WORKFLOW_URL to know its host" >&2; exit 1; }
    put LANE_WORKFLOW_KEY "$workflow_key" set-custom --env LANE_WORKFLOW_KEY --host "$workflow_host" --value-stdin
fi
```

Keep this block when your `local/secrets` replaces `./secrets`. Only the key is proxied, so a lane gets the `se` stand-in and never the real key.

For a private Linear download, supply a personal API key on the Mac and restrict its proxy entry to
`uploads.linear.app`. The orchestrator can then [stage the file](../../docs/trackers.md) when the
tracker tools return base64 text or hide the signature. Keep keys out of issue text and chat.

Then run `./secrets --cloud`, and check with `sbx --cloud secret ls`. The next `./lane up` writes each such key's variable and hosts in `$HOME/.lane-keys`. The brief tells the team the value is a stand-in, and the orchestrator names any key the backlog needs that is missing. A running lane gets a new key only when it is made again.

## Making it yours

Start with [`.env.example`](../.env.example), which lists every setting. For what does not fit on one line, git ignores a `local/` folder here:

| File | What it does |
|---|---|
| `local/bin/lane-setup` | Runs in the freshly cloned repo, if `LANE_SETUP` is not set |
| `local/bin/lane-review` | Reviews a ticket before its first push, if `LANE_REVIEW` is not set |
| `local/home/`, `local/etc/` | Copied over the image's own settings for each CLI |
| `local/plugins/<name>/` | A plugin your repo's own rules call (a review or slop-check command), as its folder with `.claude-plugin/plugin.json` and `skills/`. Claude seats load it with `--plugin-dir`, and every other CLI reads its skills. Keep logins out, as for `home/` |
| `local/sign-in` | Run on your Mac by `./lane up` with `auth-admin`, `auth-owner`, `auth-user` and each other `auth-<name>` saved in `local/` (lowercase letters, digits and hyphens after `auth-`; any other name is skipped), once for each lane: prints a fresh browser sign-in (a Playwright storage state) that goes in place of the saved `local/<name>.json`, or exits non-zero to send the saved one |
| `local/secrets` | Runs in place of `./secrets`, with `--cloud` (send to Docker) or `--lane` (print shell exports for the lane) |

Make the `bin` files, `sign-in` and `secrets` executable. Keep logins out of `bin`, `home` and `etc`, which go into the image.

After changing anything in `local/` but `secrets` (`local/plugins` too), or the plugin, run `./build && ./lane upload`. The plugin goes in as last committed. New lanes use the new image, and running ones keep theirs.

## Not tried yet

- A lane on API keys alone. The real runs so far used CLI logins, handed over by a `local/secrets`.
- A team doing real work through your own CLI API proxy. In one lane, all 11 seats opened through one, and one seat of each CLI answered a prompt.
- Several lanes working at once. They share one GitHub account's hourly API allowance.
