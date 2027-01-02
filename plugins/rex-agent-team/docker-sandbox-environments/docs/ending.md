# Ending a lane

This page describes Docker lanes. For `LANE_CLOUD=se`, see [Sandbox service](../README.md#sandbox-service) for completion, timeout, manual removal, and how its save reaches your Mac. What is saved is the same.

**Usually you do nothing.** The team's brief tells it that the lane is temporary. When its work is finished, or you tell the orchestrator to wind down, it pushes its branches, puts a handoff in Linear or GitHub, and runs `lane-done`. When only your answers are left, it asks you every open question, waits five hours after the last one, and then does the same. `lane-done` refuses while `board left` names anything still open (a reply of yours nobody answered, a ticket still taken, a started ticket with no handoff; a PR still open needs only its ticket's handoff), and lists it. It takes no arguments: `lane-done --help`, or anything else after it, prints its usage and leaves the lane up. Your Mac does the rest, in about two minutes:

1. Saves each Rex pane's screen and scrollback that it can read, then stops the team, so the logs stop changing. A pane it cannot read is left out, and doesn't stop the lane being saved and deleted.
2. Copies every seat's session logs, the panes, the run folder, and any work that was not pushed.
3. Checks the copy: every file against its checksum in the lane, the board and messages against the lane's own count, and—when `lane-saved/session` names an orchestrator session across any supported CLI (Claude, Antigravity, Codex, Pi, or Grok/Cursor)—that a matching orchestrator log came in that CLI's log folder. A file that did not come whole is named in the run's `save.log`. A trace (a session log) or unpushed work that did not come holds the lane, also when the lane itself could not read it; a file of the run folder, a pane or a reading of the repo does not.
4. Deletes the lane.
5. Converts the logs to ATIF, one shared format for every CLI's logs, if `.env` sets `LANE_CONVERT`.

**If a trace, the record or unpushed work could not be saved, the lane stays up**, still billing, and the Mac shows a notification, once. `sync/<lane>.log` says why. What did come stays on the Mac, in `incomplete-<vm id>` in the lane's folder, so its traces are there even if the lane runs out of time. It is the fullest copy of all the tries, with every file that only another try brought, and goes once a save passes. It is not a saved run: trace-to-skill is not told of it. The Mac tries again every 5 minutes while it can reach the lane and read its record, which every save copies (a try that fell due while it could not waits until it can); `./lane rm <lane>` tries at once. A lane saved before a step after it failed (Docker would not delete it) is not copied again: the next try, or `./lane rm <lane>`, goes straight to deleting it. A lane that stops before the next try is not tried again: the notification says so, and `./lane rm <lane>` saves and deletes it.

The Mac has to be awake, and copying the lane's record. `./lane up` starts that, and `./lane sync <lane>` starts it again after a Mac restart. It keeps copying while the lane runs, however quiet, so a late `lane-done` is still seen. After 20 minutes of quiet, the Mac notifies you once and nudges the orchestrator if the team has started. That copy is also what the next lane of the same name starts from: a board's report cards last only as long as the Mac's database `lanes` does.

A `lane-done` that the Mac missed still counts: the lane ends when the copying starts again, even if you have since given the team more work.

With an hour left before [the lane’s deadline](starting.md#how-long-it-lasts), your Mac asks the team once to wrap up and run `lane-done`. If the team has yet to start, the Mac notifies you instead.

## Ending one yourself

```
./lane rm <lane>
```

Choose **`y`** to wind down. Your Mac contacts every seat in the live roster directly via `team send --when-idle`, including the orchestrator. Each seat gets the request even if delivery to another fails. It asks them to stop taking or assigning work, finish a safe step, push only authorized changes that passed review, verify any push, leave a ticket handoff, and run `board drop` or `board block` on unfinished tickets so `board left --end` can close the board. The request grants no new permission to push.

The terminal lists missing acknowledgements and shows `board left`. Every ten seconds, or when you press Enter, the Mac checks again. The VM tracks delivery to each seat across SSH reconnects. It retries failed sends and waits for a reply from anyone who already received the request or may have received it. Each seat acknowledges with the `team log` command in its message. Only replies from this run for this request count. Once every seat acknowledges, `board left --end` checks for unfinished work and closes a clear board to changes under the same lock. The same five steps above then start automatically. If you keep the VM after a failed save or lost connection, use `board left --resume` before continuing work on a closed board.

- Type **`now`** at either prompt to stop immediately and start the checked save. Use it if a seat is rate-limited, the team never started, or you are retrying a save. At the first prompt this skips sending messages.
- Type **`q`** while waiting (or interrupt with Ctrl-C) to exit without starting the save. The Mac runs `sync/wind-down.sh --cancel` to remove the shutdown lock, log `shutdown-canceled`, and send `"Manual shutdown canceled; resume work."` to the orchestrator. The lane keeps billing while running, and its normal deadline and automatic shutdown still apply.
- If the copy fails verification, answer **`n`** to “Delete anyway?” to keep the VM for recovery; this also cancels any active manual shutdown request and reopens the board if it was already closed (when no other shutdown request remains active). `now` never skips verification. If the cancel command could not reach the VM, `board left --resume` reopens the board, clears any remaining manual shutdown state, and wakes the watchers.

The Mac supplies the shutdown script over SSH. It works with an existing image that has the team and board commands.

## What is saved

Each lane gets a folder named after it in `~/.local/share/rex-lanes` (or `LANE_SAVED`), and each save of it a run folder in that, named `<date>-<time>-<first 8 characters of the orchestrator's session id>` (the VM id's last 8 when no orchestrator ran), so runs sort oldest first. A run holds:

| Path | What |
|---|---|
| `.claude/`, `.codex/`, `.gemini/`, `.grok/`, `.pi/` | each CLI's session logs |
| `.local/state/rex-agent-team/` | the run folder: plans, handoffs, messages |
| `.local/state/rex-agent-team/usage.tsv` | how busy the VM was, every 15 seconds: load, CPUs, memory available, swap, processes killed for memory and the share of time spent waiting on memory, to tell whether a smaller VM (`LANE_CPUS`, `LANE_MEMORY`) would do |
| `lane-saved/unpushed/<repo>/` | work that is not on the main branch on GitHub |
| `lane-saved/panes/` | each Rex pane that could be read, as HTML, named by its seat's window, as it looked before the team stopped |
| `lane-saved/commits/` | `start.json` and `end.json`, the readings `lane-commits` took (run.json's `commits`) |
| `lane-saved/outcomes.json` | the masked current-run board report from an image with a compatible collector and a readable, nonempty board |
| `lane-saved/same-name/<n>/` | a file whose path differs from another's only in upper and lower case, which a Mac takes for one name, under its own path |
| `linear/<project>/` | the Linear board as it stood when the lane started, with `LANE_LINEAR_KEY` ([below](#the-linear-board)) |
| `linear-end/<project>/` | the same as the team left it, read once the run was saved and the lane deleted |
| `atif/` | the converted logs |
| `save.log` | how the save went: how many files came whole, each that did not, each saved under another name, what the lane said, and every earlier try |
| `run.json` | the lane's name, the orchestrator's session id (null when none ran; captured in `lane-saved/session` across Claude, Antigravity, Codex, Pi, and Grok/Cursor), `workflow_id` and `run` (both null when no workflow was connected), the VM id, when it was saved, `commits`: where the repo started and ended, and `seats`: each seat's `cli`, `model` and `reasoning`, and in `sessions` the `id` of each of its chats, oldest first (a cleared seat starts a new one). trace-to-skill reads `session` and `seats` to put every chat under the orchestrator's; without them it goes by the messages it finds and leaves out a chat that got none |

When the lane was connected to a live workflow, your Mac tells the workflow that its run ended:

- **After a save**, by `lane-done` or `./lane rm`: the `workflow.run.ended` event, which can start a round there. It is the last step, once the lane is deleted and its row is in `saved`.
- **When the lane stops or is deleted before a save**, as at Docker's time limit: a plain end, with no event. If `./lane rm <lane>` can still save it, that sends the event.

After `./lane rm` the workflow may get both, in either order: the event still counts, and the plain end changes nothing.

The Mac validates the saved report and masks credential-shaped seat and model labels before including it in the event. An empty or unreadable board, an older lane image without compatible collection, or an invalid saved report leaves the event without outcomes. On the older workflow's unknown-field error, the Mac sends the event again without them.

With no answer or a server error it tries up to five times. If the workflow still was not told, `./lane rm` or `sync/<lane>.log` gives the command that sends it again, and the save stands. The plain end needs the Mac copying the lane's record; without that, the run stays open until you end it in the app.

`workflow_id` is the workflow's UUID, which `lane-start` records only after `se workflow connect` succeeds. `run` is the name of the team's newest run folder, which the seats' traces carry.

`commits` is `{"start": ..., "end": ...}`. Each reading has `at` (UTC), `repo` (owner/name), `remote` (the default branch on GitHub at that moment: `ref` and `sha`, or `error` when GitHub could not be read) and `checkout` (the lane's clone: `path`, `sha`, `branch`, and `dirty` when it held changes not committed). `start` is taken by `lane-start` right after the repo is pulled, before any seat starts, and is never taken again in that lane; `end` by `lane-done`, or by the save when the lane ended without it. A reading the lane could not give is null. A run of the work is `start.checkout.sha` to `end.remote.sha`.

### The Linear board

Linear keeps no old version of a board, so an eval of a run needs a copy from when the run began, and one from when it ended to score against. With `LANE_LINEAR_KEY` in `.env` ([step 7](setup.md#7-linear-and-other-tools)), `./lane up` takes one before the team starts, and the save puts it in the run as `linear/`. Until then it is in `~/.local/share/rex-lanes/<lane>/linear-<vm id>/`. A copy that fails is said, and the lane starts anyway.

The second, `linear-end/`, is taken once the run is saved and the lane deleted, so a slow Linear never keeps a lane up. When it fails, `save.log` says so and the run is saved without it. Both hold the whole board, so what other people and other lanes changed in between is in the second too.

`./lane linear` takes one at any time, for a team that is not a lane too. Each copy is a new folder, `<date>-<time>/`, in `~/.local/share/rex-lanes/linear-boards/` or in the folder you name (`./lane linear ~/boards`), and the command prints where. The folder appears once the copy is whole.

A copy has every project the key can read, with or without issues, each in a folder named as in the project's link. A project that teams share has a folder for each team, with the team's key at the end of the name. In each folder:

| File | What |
|---|---|
| `board.json` | the project, its team's statuses, and its issues: text, status, priority, labels, parent, dates, links to other issues, comments and replies. `captured` is when the copying began and ended |
| `attachments.json` | what is attached to those issues, with the file itself (`base64Content`) when it was uploaded to Linear |

They are the two files that the `rex-agent-teams` gym of trace-to-skill loads into its Linear stand-in: give an eval the pair in `linear/`, from the project that the team worked on. To have trace-to-skill build a new eval from the run, copy that project's `board.json` to `linear-board.json` at the top of the run's folder, the one name it looks for. People are `person-1`, `person-2` and so on, numbered anew in each copy, and links into your workspace go to `linear.test`, so a team in an eval is never sent to the real board. Not in a copy: archived issues, issues in no project, Linear documents, and images inside a text. Ticket text is copied as it is, so read it before you publish an eval.

### The record

The board and messages are in the Mac's Postgres, database `lanes`. Its `lane` table says which session logs are whose: `agents` lists each seat's CLI sessions, oldest first, as `{"orchestrator": ["<id>"], "agent3": ["<id>", "<id after a /clear>"]}`, so `select name, agents from lane` matches every log to its seat. Once a run is all in its folder (and its logs converted, with `LANE_CONVERT`), the save adds a row to the `saved` table (`vm`, `lane`, `folder`, `saved_at`), whose trigger notifies channel `run_saved`: trace-to-skill listens there to refine from the run, and reads the table to catch up on runs saved while it was off. Login files are never copied, but a log can hold anything an agent printed, so only you can read the folder. Keep it that way.

Each registered worktree is saved once. The parent’s untracked-file archive skips nested checkouts, including their Git metadata and ignored files. An independent checkout listed by Git as an untracked directory gets its own save under `lane-saved/unpushed/<repo>/nested/<checkout path from home>/`. To restore it, use that folder as `U` in the instructions below.

Work inside a git submodule is not saved, and neither is that of a checkout git cannot read: the rest is copied to `incomplete-<vm id>`, and the lane stays up until you push that work yourself.

Not saved: files git ignores, `~/.cache`, and anything else on the lane's disk.

## Getting unpushed work back

The next `./lane up` of the same name puts the newest save's `unpushed/` in that lane as `$HOME/.lane-unpushed`, and its orchestrator takes what it needs. The steps below are for a lane of another name, an older save, or your own clone.

In a clone of the repo, with `U` set to that run's `lane-saved/unpushed/<repo>`:

```
git fetch origin                                                   # the bundle builds on the main branch
git fetch "$U/commits.bundle" 'refs/heads/*:refs/heads/lane/*'     # its commits, as branches under lane/
git fetch "$U/commits.bundle" 'refs/stashes/*:refs/heads/lane-stash/*'  # its stashes, each as a branch
git apply "$U/<worktree>.patch"                                    # changes that were never committed
mkdir "$U/new" && tar -xf "$U/<worktree>.new-files.tar" -C "$U/new"  # files that were never added: copy over what you want
```

`git bundle list-heads "$U/commits.bundle"` lists everything in it, commits on no branch included. A stash that the lane had no disk space for is a `stash-<id>.patch`.

Never unpack the `.tar` in your clone: the lane wrote it, and a file it put under `.git` could run on your Mac.
