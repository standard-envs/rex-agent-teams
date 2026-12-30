# Architecture

You give a team an issue. An orchestrator and ten more agents plan it, build it, check it and merge it, in a VM or container of their own that is deleted when they finish. Your Mac keeps the record.

1. [How it all fits together](#how-it-all-fits-together)
2. [Where a lane can run](#where-a-lane-can-run)
3. [Inside one lane](#inside-one-lane)
4. [From an issue to a merged pull request](#from-an-issue-to-a-merged-pull-request)
5. [The life of a lane](#the-life-of-a-lane)
6. [Where your keys are](#where-your-keys-are)
7. [Where everything is kept](#where-everything-is-kept)
8. [Why it is built this way](#why-it-is-built-this-way)
9. [What can go wrong](#what-can-go-wrong)
10. [Not tried yet](#not-tried-yet)

The pictures show a lane in Docker's cloud, one of [four places a lane can run](#where-a-lane-can-run). A team started straight on a Mac or a Linux server works the same way, without the VM around it.

## Explore the application

- [Interactive architecture diagram](rex-runtime.html) follows a team from its lineup through ticket assignment, review and cloud export.
- [Runtime map](runtime-map.json) lists the commands, seats, message routes and storage for all seven configurations. It describes the source at the recorded revision. For an individual run, check its saved lineup for overrides.
- [Dependency explorer](architecture-analysis.html) shows how the shared Python modules in `plugins/rex-agent-team/scripts` call and import one another.

Download either HTML file and open it in a browser. The explorer’s recheck command assumes you are at the repository root with Archify installed in `~/.agents/skills`.

## How it all fits together

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/overview-dark.webp">
  <img alt="Your Mac starts a team in a VM in Docker's cloud. The team works with Linear, GitHub and the AI models, its logs are saved on your Mac, and what they teach goes into the next team." src="images/overview.webp">
</picture>

1. **Start.** `./lane up` makes a VM and opens the team in it.
2. **Tickets.** The orchestrator reads the issue and splits it into tickets, one pull request each.
3. **Code.** Agents push branches, open pull requests and fix what the reviewers find.
4. **Copy.** Your Mac keeps one connection open to the VM and copies the team's board and messages as they change. With a [workflow set](../plugins/rex-agent-team/docker-sandbox-environments/docs/starting.md), every agent's session is also traced live to that workflow's page.
5. **Save, then delete.** When the team is finished, your Mac saves every log, checks them, and deletes the VM.
6. **Learn.** When `.env` sets `LANE_CONVERT`, the logs are converted to one format, ATIF, ready for Trace to Skill to Eval, a separate tool that turns them into better skills and into Harbor evals you can rerun to prove each skill helps.

## Where a lane can run

| | Docker's cloud | The sandbox service | A machine of yours, as a VM | A machine of yours, as a container |
|---|---|---|---|---|
| Setting | None, the default | `LANE_CLOUD=se` | `LANE_HOST=<machine>` | `LANE_RUNTIME=docker`, and `LANE_HOST` for another machine |
| Its image | `./build`, then `./lane upload` | The service builds one at each launch | `./build`, then `./lane upload` | A published one, with your `local/` files added by `./lane upload` |
| Your keys | With Docker's proxy | Saved on the service | With Docker's proxy on that machine | In a second container beside the lane, but for the models' |
| The last lane's board | Goes on with it | Starts empty | Goes on with it | Goes on with it |
| Saved and deleted by | Your Mac | The service | Your Mac | Your Mac |
| Cost while it runs | Docker credits | What the service charges | None | None |

The team, the board and the copy on your Mac are the same in all four. Setting one up: [cloud lanes](../plugins/rex-agent-team/docker-sandbox-environments/README.md), [the sandbox service](../plugins/rex-agent-team/docker-sandbox-environments/README.md#sandbox-service), [a machine of your own](../plugins/rex-agent-team/docker-sandbox-environments/docs/own-machine.md), and [plain Docker containers](../plugins/rex-agent-team/docker-sandbox-environments/docs/own-machine.md#plain-docker-containers).

## Inside one lane

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/inside-a-lane-dark.webp">
  <img alt="One VM holds eleven agents in Rex terminals, their messages, the Postgres record, the live board, the plugin and the repo." src="images/inside-a-lane.webp">
</picture>

| Part | What it does | Where |
|---|---|---|
| Launcher | Reads a lineup and a roster, opens a Rex terminal per agent and starts its CLI | [`orchestra.py`](../plugins/rex-agent-team/scripts/orchestra.py) |
| Board | Every ticket: who has it, its state, its review rounds, and its grades with the reasons | [`board.py`](../plugins/rex-agent-team/scripts/board.py) |
| Live board | Draws the board as a web page, and sends your comments to the agent on that ticket | [`board_server.py`](../plugins/rex-agent-team/scripts/board_server.py) |
| Messages | `team send` to one agent, `team assign` to hand over a ticket | [`team.py`](../plugins/rex-agent-team/scripts/team.py) |
| Slack bot | Posts the question the orchestrator is blocked on you for, and brings back your replies ([how](../plugins/rex-agent-team/docs/slack.md)) | [`slack.py`](../plugins/rex-agent-team/scripts/slack.py) |
| Inbox | Hands a message to a Claude agent through hooks, and wakes it if it is idle | [`inbox.py`](../plugins/rex-agent-team/scripts/inbox.py) |
| Guard | Runs before each command in all five CLIs, and refuses the four things in the picture and a short list of other risky commands | [`team_guard.py`](../plugins/rex-agent-team/hooks/team_guard.py) |
| PR queue | Watches PRs from the repo's own people, puts each one GitHub is done with on the board, and tells the orchestrator | [`pr_queue.py`](../plugins/rex-agent-team/hooks/pr_queue.py) |
| Second AI | Reads what an agent said against what it ran, and warns it about each mistake | [`checker.py`](../plugins/rex-agent-team/scripts/checker.py) |
| First review | Reviews a ticket once, before its first push | [`review.py`](../plugins/rex-agent-team/scripts/review.py) |
| Skills | How to do each job. An agent is told to read only the ones for its ticket | [`roles.toml`](../plugins/rex-agent-team/skills/roles.toml) |
| Record | Postgres, or plain files for a lineup without a `store` | [`store.py`](../plugins/rex-agent-team/scripts/store.py), [`schema/`](../plugins/rex-agent-team/schema) |

Which agent gets which work is in [tiering](../plugins/rex-agent-team/docs/tiering.md). A team can also run [with no rungs](../plugins/rex-agent-team/docs/tiering.md#a-team-with-no-rungs): the orchestrator then picks by how each model did in every lane so far.

## From an issue to a merged pull request

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/issue-to-merge-dark.webp">
  <img alt="An issue becomes tickets. An agent plans one, the orchestrator approves the plan, the agent builds it while a second AI warns it about each mistake, the orchestrator approves the diff, review bots read it, the orchestrator merges it, and another agent checks the real app." src="images/issue-to-merge.webp">
</picture>

The red diamonds are the three places where work stops until the orchestrator says yes:

- **The plan.** Has the agent read the right code, and is this one pull request or several?
- **The diff.** Is it what was planned, and does it follow the repo's rules?
- **The merge.** `board ready` checks the newest commit for pending reviews, open threads and required checks. The orchestrator can skip a slow review bot by login with `--without <bot>`. The guard lets `gh pr merge` through only for a commit that passed it.

The teal row is the second AI. Each time the builder commits, pushes, opens its PR or ends its turn, the second AI reads what the builder said against what it ran, and warns it about each mistake, such as tests reported green that never ran. It never stops the work: the builder answers the warning on the board, and the same kind of mistake again goes to the orchestrator too.

The rules behind this are in the [orchestrator's loop](../plugins/rex-agent-team/skills/orchestrator/orchestrator-loop/SKILL.md).

## The life of a lane

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/life-of-a-lane-dark.webp">
  <img alt="Build an image, upload it, start a lane, let the team work, save and check its logs, delete the VM, and feed what was learned into the next image." src="images/life-of-a-lane.webp">
</picture>

| Part | What it does | Where |
|---|---|---|
| `./build` | Makes the image: the five CLIs, Rex, Postgres and the plugin as last committed | [`build`](../plugins/rex-agent-team/docker-sandbox-environments/build) |
| `./lane` | Starts, copies, saves and deletes lanes, from your Mac | [`lane`](../plugins/rex-agent-team/docker-sandbox-environments/lane) |
| `lane-start` | Inside the VM: settings, Postgres, then the team | [`bin/lane-start`](../plugins/rex-agent-team/docker-sandbox-environments/bin/lane-start) |
| `lane-done` | Inside the VM: the orchestrator's note that the work is finished | [`bin/lane-done`](../plugins/rex-agent-team/docker-sandbox-environments/bin/lane-done) |
| Saving | Packs up the logs and any work that was not pushed | [`sync/pack.sh`](../plugins/rex-agent-team/docker-sandbox-environments/sync/pack.sh) |

To run one: [starting a lane](../plugins/rex-agent-team/docker-sandbox-environments/docs/starting.md) and [ending a lane](../plugins/rex-agent-team/docker-sandbox-environments/docs/ending.md).

## Where your keys are

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/keys-dark.webp">
  <img alt="API keys stay with Docker's proxy and agents see a stand-in. Logins you hand over yourself can be read by agents. A proxy of your own keeps logins on your own machine." src="images/keys.webp">
</picture>

Linear's login stays with Docker too. The agents reach it through Docker's MCP gateway.

The picture is for lanes that Docker's `sbx` runs. On the sandbox service your keys are saved there. A plain Docker lane has [a second container beside it](../plugins/rex-agent-team/docker-sandbox-environments/docs/own-machine.md#plain-docker-containers) that holds your GitHub, workflow, MCP, Slack and app keys, and adds each one only to requests to the site it belongs to. The key for the models, or for a proxy of your own, is in the lane, where agents can read it.

## Where everything is kept

"The VM" is the container in a plain Docker lane. On the sandbox service, the service makes the save.

| What | Where | When it goes |
|---|---|---|
| Code | GitHub, and worktrees in the VM | The worktrees go with the VM |
| Issues and handoffs | Linear or GitHub | Never |
| Tickets, messages, comments, grades | Postgres in the VM, copied to the `lanes` database on your Mac | The VM's copy goes with it. Your Mac's stays |
| Plans, brief, inbox | The run folder in the VM | Saved to your Mac, then goes with the VM |
| How each model has done, over every lane | The `master_grades` table of the `lanes` database on your Mac, which sends it to each running lane | Never |
| Live traces, if you set a workflow | That workflow's page | Not with the VM |
| Each agent's full session log | The CLI's own folder in the VM | Saved to your Mac, then goes with the VM |
| Your settings and keys | `.env` on your Mac, which git ignores | Never goes into the image |

## Why it is built this way

| Choice | Why | What it costs |
|---|---|---|
| A VM or container of its own per team | Teams can't touch each other or your Mac, and every run starts clean | A minute or more to start, and in a cloud it bills while idle |
| Every agent in its own terminal, with no hidden helpers | You can watch and interrupt all of them, and everything they do is in a log | More terminals, and more messages between them |
| Five CLIs | A reviewer from another company can catch what the builder's own model misses, and a cheap model can do cheap work | Each has its own hooks, logs and quirks |
| One record, read fresh each time | The board always shows the latest, and a restart loses nothing | Every command asks the database |
| The team ends its own lane | Nobody has to remember to stop the bill | Your Mac must be awake to save it |

## What can go wrong

| If | Then |
|---|---|
| Your Mac sleeps or restarts | The team keeps working, up to the time limit on its VM. `./lane sync` starts the copying again |
| The save fails a check | The VM is kept, still billing, and your Mac shows a notification |
| A lane goes quiet for 20 minutes | Your Mac notifies you once and nudges the orchestrator if the team has started. It stays connected, so a late `lane-done` still ends the lane |
| A command keeps starting processes | At 256 of them the lane stops the whole command, and tells the orchestrator which agent ran it |
| An agent dies | Its ticket stays on the board, and the orchestrator gives it to another |
| Two findings have the same cause | The ticket is held until the orchestrator orders a redesign |
| A merged change breaks something | An urgent ticket opens, and work built on that change does not merge until it is done |

Fixes for what you might see: [fixing problems](../plugins/rex-agent-team/docker-sandbox-environments/docs/problems.md).

## Not tried yet

- A lane on API keys alone. Real runs so far used CLI logins or a proxy of your own.
- The end of the learning loop: an eval that shows a changed skill made the team better. Saved runs have led to changes in the skills, each through a reviewed pull request.

## Changing the pictures

Each has an editable `.excalidraw` file in [`images/`](images). Open it at [excalidraw.com](https://excalidraw.com), export a light and a dark PNG, and convert both with `cwebp -lossless`.
