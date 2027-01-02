# Starting a lane

This page describes Docker lanes. For `LANE_CLOUD=se`, see [Sandbox service](../README.md#sandbox-service), including how to open the lane in Rex.

First, the [one-time setup](../README.md#set-up-once-per-mac), step by step in [Setting up a Mac for lanes](setup.md). [Every command](commands.md) is the short list to copy from.

## Start one

```
./lane up billing                    # the repo in LANE_REPO
./lane up billing owner/other-repo   # or another one
LANE_HOST=build-box ./lane up billing   # on a machine of yours, not Docker's cloud (own-machine.md)
LANE_HOST=mac ./lane up billing         # on this Mac
LANE_ROSTER=e LANE_RTK=true ./lane up billing   # settings for one lane go in front, as many as you like
```

Name a lane after its board. The name is the team's, so a lane starts with the board of the last lane of that name as your Mac saved it: its tickets, grades, notes, comments, messages and logbook, before any seat starts. It also gets the work that lane never pushed, in `$HOME/.lane-unpushed`. Seats, their sessions and `lane-done` start fresh. A name is letters, digits and `-`. A lane from an image built before this was the team `lane` whatever its name, so the first lane of a name on a new image starts with an empty board.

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

### A design skill for a front-end team

With `"impeccable": true` in its roster file, a team starts with [impeccable](https://github.com/pbakaus/impeccable), a design skill with a checker:

```
{ "impeccable": true, "orchestrator": { ... }, "seats": [ ... ] }
```

Put it in that team's own file in `rosters/`, and every other roster starts without it. In roster A it would reach every roster laid over A, except one that says `"impeccable": false`.

Every seat gets the skill. The checker reads each UI file a seat writes and hands it what it finds: after the edit in Claude Code, Codex, Grok and Pi, and when the turn ends in those and Antigravity. The brief then tells the team that a seat that did not build a page reviews it before its PR, with the skill's `critique` (out of 40) and `audit` (out of 20), and that both scores count in the builder's grade. When a ticket leaves the look of a new page open, the seat shows you a few directions as cards in the [live view](#while-it-runs), and the orchestrator asks you: press **Build this one** there, or reply with a card's name. With no answer in five hours the seat takes the one it recommended.

The image holds the project's whole repository, its docs included, at release 4.13.22, in `~/.local/share/impeccable`. A lane installs it from there and downloads nothing, and its usage reports and update checks are off. This lane's own files for it, the team's text and Grok's hook, are in `home/.local/share/impeccable/lane/` here. An image built before this was added ignores the key, so make a new one first: `./build && ./lane upload` for `sbx` lanes, `LANE_CLOUD=se ./lane build` for the [sandbox service](../README.md#sandbox-service), and for plain Docker lanes a new portable image, with `LANE_PORTABLE_IMAGE` naming it ([how](commands.md#after-you-change-something)). To take a newer release, change the version, the tag and the commit in `lane.dockerfile`.

### One board for every roster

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

### Grades from every lane

The orchestrator says what each finished ticket was worth, with the reasons ([grades](../../README.md#grades-the-defect-class-stop-and-the-toolkit)). Your Mac adds the grades of all lanes up by model, in the table `master_grades`, and sends it back to every lane that is running, cloud lanes too, each time it changes. In a lane, `board models` shows it by model and `board work` by type of work. An orchestrator whose roster has no rungs reads that before it hands out a ticket. **Show master board** on any lane's board has all of it on one page, where you can [grade work yourself](../../README.md#the-board-and-comments). To read it on the Mac:

```
psql lanes -c "select model, tickets, average, good_at, bad_at from master_grades order by average desc"
psql lanes -c "select w->>'work' work, model, w->>'average' average, w->>'pieces' pieces from master_grades, jsonb_array_elements(work) w order by 1, 3 desc"
psql lanes -c "select lane, ticket, model, entry->>'grade' grade, entry->>'what_happened' what_happened from grades order by updated_at desc"
```

`master_grades` is built from the lanes' own grades by the function `update_master()`, each time a lane sends new ones. It starts empty: PRs graded before this have points and no words, and are not in it. A ticket counts once its orchestrator has graded it. `metrics` holds the average of the attempts at tickets that ended in a PR (`pr_average`) apart from the rest (`other_average`): only a PR has review rounds to lose points on. `work` holds its average and number of pieces for each type of work. A plan counts as a piece of its own, under "planning". Before the parts of a ticket had letters, work with no PR was an A nobody gave: `results` still has those, marked `counted: false`, and no average counts them. The table `work_names` says which type a name stands for; the lanes fill it with `board work "<name>" --into "<type>"`, and a row with a lane and a ticket sorts that one grade. The table `rated` has your own grades, of one piece of work or, with no ticket, of a whole run; the newest that fits a piece is half of its `total`, and every average counts the `total`. `good_at` and `bad_at` keep what every run said, one per line with its lane and day, the newest first. A lane from an image built before this sends no grades and gets none.

**The board** is a live page. `./lane board <lane>` opens it through a tunnel only your Mac can use. A comment there reaches the seat on that ticket.

**The live view** is one page with every seat's browser, by seat: pick one on the left to see what it has open as it happens, and press the padlock to click and type in it. `./lane board <lane>` prints its address, **Show live view** on the board opens it, and a lane on the sandbox service lists it under Ports. A seat that wants to show you something leaves it open there and names itself in the question, in Slack too. Those browsers may be signed in as you, so it is open to your Mac alone, through a tunnel like the board's. A lane from an image built before this has none.

**Its bot in Slack:** every lane can bring one, which asks you what its orchestrator is blocked on you for and carries your talk in the thread both ways ([set up once](../../docs/slack.md)).

**The orchestrator on a phone:** `./watch <lane>` in a Rex terminal on the Mac mirrors the orchestrator's screen, for a phone that reaches only the Mac's Rex. Any key lets you write to it.

**Linear:** connect it once on the MCP page of Docker's site (agentic-platform.docker.com/mcp). Every seat of the lane then has its tools with no sign-in, whatever its CLI (Claude, Codex, Antigravity, Grok, pi). They can change things in Linear as well as read them. Docker adds these servers only when a lane is created, so first put `LANE_MCP=linear` in `.env`, or `LANE_MCP=linear,notion` for more than one.

**The setup check:** the orchestrator runs it once before any seat pushes. It names each CLI whose seats have no tracker tools (`lane-mcp --check`, on a lane with an MCP gateway) and what the repo's pre-push hook still lacks (`lane-ready --check`), and fails if either finds a gap.

**Plugin changes:** the lane clones this plugin's own repo, the one `./build` recorded ([Plugin repo](../README.md)), so a seat can see whether a fault in the plugin is fixed already. At wind-down the team writes the run's agreed plugin changes in its handoff, under 'Plugin change', and opens no PR for them. A clone that fails is named (`lane-start: no clone of the plugin repo ...`), and the lane still starts.

## How long it lasts

A lane on [a machine of your own](own-machine.md) has no time limit. In the cloud, Docker stops a lane `LANE_TTL` after it was made (default 23 hours 50 minutes, the longest it allows), busy or not, and ends it 24 hours after its creation whatever happens. Your Mac being connected does not put either off. `LANE_TTL=2h ./lane up ...` sets a shorter limit, `sbx --cloud ttl <lane>` shows when it stops, and `sbx --cloud ttl +1h <lane>` gives a running lane more time.

With an hour left before Docker’s reported expiry or the 24-hour limit, whichever comes first, the Mac checks that the lane is still running and the deadline still applies. It asks the orchestrator once to finish or park open tickets, push, write the handoff and run `lane-done`. If you start the team during that last hour, it gets the warning when it starts. A marker in `sync/` records who received the warning so a restart does not repeat it. On the sandbox service, the service gives this warning itself, and the lane passes it to the orchestrator with the same request.

After 20 minutes of quiet (`LANE_IDLE`, in seconds), the Mac notifies you and nudges the orchestrator via `team send --when-idle`. A receipt in `sync/` keeps a restart from sending the nudge again while it waits for the message to appear in the record. New activity starts another quiet spell.

Both warnings go to you alone until the newest run has a board event or comment from someone other than `minder`, `checker`, `pr-queue` or `board`. Activity from these helpers and the history of earlier runs do not reset the idle clock.

A stopped lane keeps its disk, and any connection wakes it, billing again. A Rex window left open on it may do that. So to stop paying, [end it](ending.md).

## Keys

| | How a lane gets it | Can an agent in the lane read it? |
|---|---|---|
| GitHub, and the keys in `.env` | Docker's proxy adds it to each request | No, it sees a stand-in |
| `LANE_WORKFLOW_KEY`, sent by `./secrets` to the host of `LANE_WORKFLOW_URL` | Docker's proxy adds it to each request; one key serves every lane on that host. Your Mac uses the one in `.env` to [end a lane's run](ending.md#what-is-saved) | No, it sees a stand-in |
| A key your own `local/secrets` sends with `sbx --cloud secret set-custom` (see [App keys](#app-keys)) | Docker's proxy adds it to each request to its hosts; `$HOME/.lane-keys` names its variable and hosts | No, it sees a stand-in |
| Whatever your own `local/secrets` prints with `--lane` | `./lane up` pipes it in, into `~/.lane-env` | Yes, until the lane is deleted |
| `LANE_PROXY_KEY` | The same | Yes, until the lane is deleted |
| `LANE_TAILSCALE_KEY` | `./lane up` pipes it in, to join the network | It is not kept, but a seat can use the network |
| An ssh key for each host in `LANE_SSH_HOSTS` | `./lane up` makes a new one, adds it to the host's `authorized_keys` (marked `rex-lane-<vm id>`) through your own ssh, and pipes it in. The lane's brief tells the team that steps run on those hosts, such as image builds and infrastructure applies, are theirs | Yes, and a seat can do on the host whatever its user can. Saving and deleting the lane, `./lane rm`, or Docker deleting it at 24 hours takes the key off the host |

Seats run with permission prompts off, so assume they use whatever they can read. Keep your app's own `.env` out of a lane: writing code and opening PRs needs only GitHub. Never save a lane as an image.

Antigravity and Grok have no key in `.env`, so `LANE_WITHOUT` there leaves their seats out. To use them, take them off that list and use your own CLI API proxy. With `LANE_PROXY` set, `./lane up` asks `local/secrets` for nothing: no agent needs a login of its own, and GitHub comes from Docker, which `./secrets` gives your `gh` sign-in.

### App keys

For a plain Docker lane, name the key and its addresses in [`LANE_APP_KEYS`](settings.md), in `.env` or in front of `./lane up` for one lane. The rest of this section is for `sbx` lanes.

A ticket that calls a service of your app, such as Stripe's test mode, needs that service's key. Give it to Docker, not to the lane, from your own `local/secrets`: a bash script that runs in place of `./secrets`. Its first three lines here give it `put` and say where the keys go. Then comes a line for each key, which reads it from where you keep it:

```
here=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
. "$here/settings"
on=${2-}  # the machine, when ./secrets calls this with --host <machine>
put GitHub "$(gh auth token)" set --force github
put STRIPE_SECRET_KEY "$(sed -nE 's/^STRIPE_SECRET_KEY=//p' ~/<app>/.env)" set-custom --env STRIPE_SECRET_KEY --host api.stripe.com --value-stdin
put LINEAR_API_KEY "${LINEAR_API_KEY:?set LINEAR_API_KEY on the Mac}" set-custom --env LINEAR_API_KEY --host uploads.linear.app --value-stdin
```

For live workflow tracing, source the shared workflow file after those first three lines. It reads all three settings from this folder's `.env` (not the shell's) and sends the key only when all three are set, to the host of `LANE_WORKFLOW_URL`:

```
. "$here/secrets-workflow"
```

Keep this line when your `local/secrets` replaces `./secrets`. Only the key is proxied, so a lane gets the `se` stand-in and never the real key.

One workflow holds all your lanes. Make it once in the app, name it after the team, and set that name as `LANE_WORKFLOW`, in quotes if it has spaces: `LANE_WORKFLOW="Rex Agent Teams"`. `./lane up billing` then shows there as the lane `billing`, with each run of it underneath. On the sandbox service, lanes that run at once can share one: `LANE_TRACE_LANE=epics` puts a lane's runs under `epics`. `./lane up` finds the workflow by its name and says so if `LANE_WORKFLOW_KEY` opens none; the lane then starts untraced. If you rename the workflow, change the setting too. An id works in place of the name, there or in `LANE_WORKFLOW_ID`, the setting's first name.

As the lane starts, `lane-start` connects it with `se`, gives Claude Code seats the [live-traces](https://github.com/standard-envs/live-traces) plugin, and has `se` add its hooks for Codex, Antigravity, Pi and Grok. It says so if tracing is off for the lane, or for one CLI's seats. The team starts either way.

On the [sandbox service](../README.md#sandbox-service), by default the service gives each lane the setup's workflow and a stand-in key. Set `LANE_WORKFLOW` or `LANE_WORKFLOW_ID` to send the lane to another workflow: `./build stage` resolves a name with `LANE_WORKFLOW_URL` and `LANE_WORKFLOW_KEY` from `.env`, bakes only the UUID into the staged image as `SE_WORKFLOW_ID`, and fails if the name opens none. Changing it needs a new `LANE_CLOUD=se ./lane build` or `up`, and a host image that supports the override. `lane-start` adds the same hooks, names the lane, its run and each seat in what they send, and `lane-done` tells the workflow that the run ended.

For a private Linear download, supply a personal API key on the Mac and restrict its proxy entry to
`uploads.linear.app`. The orchestrator can then [stage the file](../../docs/trackers.md) when the
tracker tools return base64 text or hide the signature. Keep keys out of issue text and chat.

Then run `./secrets`, and check with `sbx --cloud secret ls` (`sbx secret ls` on the machine in `LANE_HOST`). The next `./lane up` writes each such key's variable and hosts in `$HOME/.lane-keys`. The brief tells the team the value is a stand-in, and the orchestrator names any key the backlog needs that is missing. A running lane gets a new key only when it is made again.

## Making it yours

Start with [`.env.example`](../.env.example), which lists every setting. For what does not fit on one line, git ignores a `local/` folder here:

| File | What it does |
|---|---|
| `local/bin/lane-setup` | Runs in the freshly cloned repo, if `LANE_SETUP` is not set |
| `local/bin/lane-review` | Reviews a ticket before its first push, if `LANE_REVIEW` is not set; `review.py` exports `TEAM_REVIEW_BASE` (`--base`, or `origin/HEAD` falling back to `origin/main`) and `TEAM_CLI` (the seat's CLI basename) so custom wrappers diff the requested base and route by `${TEAM_CLI:-}` rather than hardcoding seat names, and fall back cleanly on provider HTTP 429. Start Codex there without a `--sandbox` flag: its sandbox cannot start inside a plain Docker lane |
| `local/home/`, `local/etc/` | Copied over the image's own settings for each CLI |
| `local/plugins/<name>/` | A plugin your repo's own rules call (a review or slop-check command), as its folder with `.claude-plugin/plugin.json` and `skills/`. Claude seats load it with `--plugin-dir`, and every other CLI reads its skills. Keep logins out, as for `home/` |
| `local/sign-in` | Run on your Mac by `./lane up` with `auth-admin`, `auth-owner`, `auth-user` and each other `auth-<name>` saved in `local/` (lowercase letters, digits and hyphens after `auth-`; any other name is skipped), once for each lane: prints a fresh browser sign-in (a Playwright storage state) that goes in place of the saved `local/<name>.json`, or exits non-zero to send the saved one |
| `local/secrets` | Runs in place of `./secrets`, with `--cloud` (send to Docker's cloud), `--host <machine>` (send to the Docker there, for `LANE_HOST`) or `--lane` (print shell exports for the lane) |

Make the `bin` files, `sign-in` and `secrets` executable. Keep logins out of `bin`, `home` and `etc`, which go into the image.

After changing anything in `local/` but `secrets` (`local/plugins` too), or the plugin, run `./build && ./lane upload`. The plugin goes in as last committed. New lanes use the new image, and running ones keep theirs. Three lines say when a lane's plugin is old; rebuild and upload before the next lane to close the gap. First `./lane upload` says when the image it sends was built without the plugin's newest commits, as `up` sees only when an image was uploaded. Next `./lane up` says, on your Mac and before it makes the lane, when the plugin there has commits newer than the image, whatever the image's age. Then a new lane prints how many commits its plugin is behind the plugin's repo on GitHub, which an image built before the evening of 23 December 2026 does not do.

## Not tried yet

- A lane on API keys alone. The real runs so far used CLI logins, handed over by a `local/secrets`.
- On [a machine of your own](own-machine.md): a lane running for a whole day, two at once, and saving one after the machine restarted.
- [On a Mac](own-machine.md#on-a-mac): Linear for a lane's seats, and a team that worked through tickets there and was asked to wind down (`y`). A lane on the Mac you type on, and one on another Mac, have each started, answered, been traced, and been saved and deleted with `now`.
- Rex on a phone, opened straight on a lane. Rex 1.0.1 can pair a phone with a lane's own Rex, and these are its calls, but no phone has finished pairing yet. In a shell of the lane:
  1. `rex api call server.pairing.open name=<lane>` prints a `link`, for one device and a few minutes. Anyone who has it can ask to pair, so send it only to yourself.
  2. On the phone, in Rex: **+**, **Add Host**, and paste the link. It shows a six-digit code.
  3. `rex api call server.status` shows the phone that asked, under `pairing.request`. If its `code` is the one on the phone, `rex api call server.pairing.confirm device_id=<its device_id>` lets it in.

Several lanes at once have worked. They share one GitHub account's hourly API allowance.
