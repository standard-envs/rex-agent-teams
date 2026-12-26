# Changelog

All notable changes to the plugins in this repository. Versions are per plugin.

## Unreleased

- A team no longer opens a PR on this plugin at wind-down. It writes the changes it agreed on in its handoff, under 'Plugin change', and you decide what becomes a PR. A lane's GitHub sign-in needs no push access to the plugin's repo. Needs `./build && ./lane upload`.
- The minder's line about a free seat waits up to ten minutes when that seat could take only tickets the last such line already offered, so tickets kept back on purpose no longer wake the orchestrator each time a seat ends its work. A ticket not offered before and a late message still go at once.
- `team send --log` and `team log` fit a label that is too long or holds other signs, and the message still goes: other signs become spaces, the label ends at the last whole word that fits, and the one that was logged is printed. It used to stop the message.
- `board worktree-rm` on a merged ticket that is not done names `board done <ticket>` to its owner and the orchestrator, in place of saying that only they may remove the tree.
- The stop hook's reminder about an unfinished PR says that it waits while a job started with `board bg` runs.
- The orchestrator gives the user both ways when the product cannot take what they have, before anyone builds; treats a yes as covering what it cannot happen without; and keeps `Where things are` in the run's brief, which seats read and add to. The one local review comes last, after the rebase and the search for private names, in every brief.
- The stop hook (`hooks/team_stop.py`) deduplicates base-conflict reminders once per PR state alongside open-thread counts, clearing the lockfile when the PR's needs change or disappear, and reminds seats with PR needs to run slow tests or pushes through `board bg <id> -- <command>`.
- The guard (`hooks/team_guard.py`) ignores what looks like a variable assignment inside a quoted here-document when counting single-assignment scratch variables, unless a shell reads that text, or the line runs `source` or `eval` or sets a variable whose name is itself a variable or a substitution (`export $line`, `printf -v "$name"`), tracks `--` left to right in `grep`/`rg`/`ag` so `-`-prefixed patterns stay patterns, and judges `{a,b}` and a glob that starts with a name (`docker*`, `.mise*`, `$HOME/.cache/<PREFIX>*`) by the folders it names, not the whole folder above them, unless those are several worktrees.
- The lane `rtk` wrapper (`docker-sandbox-environments/bin/rtk`) drops any rewrite that places `rtk` or `rtk proxy` directly before a shell variable assignment (`NAME=...`), for every CLI rtk rewrites for, leaving the command untouched while keeping normal rewrites and per-seat `RTK_DB_PATH` accounting. Needs `./build && ./lane upload`.
- `board ready` surfaces `did not review:` (and `no reviews pending (with exclusions)` instead of `every review bot finished`) when a review bot's completed check runs at the head failed, skipped or ended neutral even if the bot left a thread reply on that head.
- An event label that `team send --log` or `team log` still refuses, as nothing in it can be fitted, is answered with the exact 41-character limit, the allowed characters and an example (`'plan sent'`), with secrets hidden. The `--log` help gives the format.
- Skills: `seat-basics` requires a standalone `cd <root checkout>` before `board worktree-rm`, routes prior-run worktrees to the orchestrator, documents `--log` event tags, requires inner `set -o pipefail` for nested `bash -c` pipelines piped to `head`/`tail`, and covers edited test files in `mypy` claims; `wind-down` routes prior-run worktrees to the orchestrator and requires checking `lane-browser` sessions, background databases in an uncut process list and every mistake row before teardown; `orchestrator-loop` orders carried-over open PRs before new assignments, forbids unapproved task/eval or production-for-eval changes and UI-only workarounds for wrong stored data, requires shared helpers or fixtures at Stop 1 when logic spans two layers, and separates local hooks, automated scores and seat reports from direct verification; `review-findings` records a one-line comment at the flagged line (or PR reply when no push is needed) when declining a recurring bot finding.
- When you write the spec, building waits for your yes on the plan, and your words reach the seats whole: a limit or an exception the team would add is a question to you. The checker looks for it too (`added-to-their-words`). Needs `./build && ./lane upload`.
- Plans start from the repo's own docs: a seat names the architecture notes, decision records and runbooks for the area before it reads the code, or says where it looked. Needs `./build && ./lane upload`.
- The orchestrator replaces a question that waits on you with `board block <id> "<new question>" --human`. It was refused, so a question was reopened to change it, or stayed out of date. Needs `./build && ./lane upload`.
- `lane-ready` leaves an npm folder alone when git does not ignore its `node_modules`, as in an example or a fixture. It used to install there, which left untracked files, or to call the worktree not ready. Needs `./build && ./lane upload`.
- With `LANE_RTK`, a command that runs `eslint` is left as typed. rtk's own run of it failed with `ESLint output (JSON parse failed`, which cut off the checks after it. Needs `./build && ./lane upload`.
- `./lane up` says when the image is older than the plugin on your Mac, with the number of newer commits, before it makes the lane. It refuses nothing. A lane from an image too old to say so itself used to start without a word. No new image needed. `./lane upload` says it of an image built before your newest commits, from the next `./build` on.
- Seats learn three rules: name the code that already owns a rule and call it (`context-check`), type the name of a temporary folder you will delete, and never delete by pattern in Claude Code, which refuses it (`seat-basics`). Needs `./build && ./lane upload`.
- A comment on the live board shows as soon as it is saved, and the page stays where it is, so several tickets can be answered one after another. The page used to wait for the save, the message to the seat and a whole new page, some 10 to 15 seconds on a busy lane with a long record. Saving now reads that ticket's events and not the whole record. The button works once per comment. Text begun while the page was fetching its next copy is kept; the old reload took it away. A lane gets it after `./build && ./lane upload`.
- `team send` gives a Claude seat on Rex a message with a newline or over 600 characters whole, up to 4,000 characters, with the path of its file after it. It used to give only the path, so every long message cost a step to open. Longer messages, other CLIs and other terminals still get the path.
- `board note` and `board handoff` say so when the text calls a PR open that the ticket does not have, and print the command that records it. Nobody is told of a review on a PR no ticket has.
- `board handoff <ticket>` with no text prints the ticket's last handoff. It was refused.
- A seat no longer reports a removed worktree, since the board records it: only one it kept, and why. The board's reminder after a merge, the skills and the team brief say so.
- The briefs and `seat-basics` count a test file that names what you changed among the tests to run before a push. `seat-basics` also covers a taken port and commands sent over `ssh` to a Mac, and the orchestrator gives each PR a ticket of its own.
- Every lane setting is on one page: [`docs/settings.md`](plugins/rex-agent-team/docker-sandbox-environments/docs/settings.md) of the cloud lanes has each environment variable, what it does, what you get without it and which command reads it, and the seat names that `LANE_WITHOUT` and `LANE_RTK` take. The root README's settings gain `AGENT_TEAM_PG_PORT` and `AGENT_TEAM_PYTHON`.
- `LANE_HOST=mac ./lane up billing` runs a lane on the Mac you type on, and `LANE_HOST=<name>` works for another Mac of yours too, not only a Linux machine. The image is the one `./build` makes, so Apple silicon runs it as it is, and Docker Desktop's memory limit does not apply. Set it up once, as [Lanes on a machine of your own](plugins/rex-agent-team/docker-sandbox-environments/docs/own-machine.md#on-a-mac) says. An ssh host of yours called `mac` needs another name.
- `./secrets` and `./lane up` work with another Mac in `LANE_HOST`: they ask for its login password once and open its Keychain, where Docker keeps its sign-in and your keys. Over ssh that Keychain is locked, so `./secrets` stopped with `cannot prompt the user for password` and `./lane up` with `macOS Keychain denied access`.
- `./secrets` replaces a GitHub, Anthropic or OpenAI key already stored on a machine in `LANE_HOST`. That machine's `sbx` asked first, with nobody to answer, so the old key stayed. A `local/secrets` of your own needs `--force` on its `secret set` lines for the same.
- The lane setup guide has a step for traces (`docs/setup.md`, step 12): sending them live to a Standard Environments workflow, and having trace-to-skill pick up each saved lane, each with a check. The problems table has the messages of a lane that is not traced.
- With `LANE_LINEAR_KEY` in `.env`, a saved lane also keeps the Linear board as its team left it, in `linear-end/` beside `linear/`, the board it started from, so an eval has both to score against. It is read once the run is saved and the lane deleted, so a slow Linear never keeps a lane up. When Linear cannot be read, `save.log` says so and the run is saved without it. It runs on your Mac: no new lane image is needed.

- `lane-mcp` leaves a multiline string in Codex's `config.toml` as it is. A line such as `[mcp_servers.docker]` inside `'''` or `"""` was read as a table header: the lines after it, up to the next header, were cut from the string, and Codex could still read the file, so nothing put them back. Needs `./build && ./lane upload`.
- `lane-mcp` puts Codex's `config.toml` back when Codex cannot read it after the edit, and the lane still says `Codex seats have no MCP servers`. It used to leave the file unreadable when it already wrote `docker` as a dotted or inline key, or `mcp_servers` as an inline table: the `[mcp_servers.docker]` table added beside it is one Codex refuses. Needs `./build && ./lane upload`.
- Lanes install `se` 0.2.4, in place of 0.2.3: a traced Grok seat shows its model and tokens, as the other seats do. Lanes get it after `./build && ./lane upload`; a running lane keeps its image.

- `LANE_HOST=build-box ./lane upload` builds the image for that machine's processor first when there is none or `./build` has made a newer one for the Mac since. It used to send the one it had, so a lane there started without what the build was for, and said nothing. A failed build sends nothing.

- The startup roll call and User Model evals name their live log in `task.toml` (`live_log` under `[metadata.ge]`), so the platform can show a run's output while it runs.

- The startup roll call and User Model evals give the team's hub 4 CPUs and 8 GB, up from 2 and 4 GB, the same as the lane its agents work in. Docker needs more than that in total: a run has the hub, the lane, the services and a review at once.

- A new run's name has the time it starts, `<yyyy-mm-dd-hhmmss>-<team>` in place of `<mm-dd-yy>-<team>`. A lane started twice in a day under one name gave both runs one name, and live tracing filed the second under the first. Runs that exist keep their names.

- The seats of the startup roll call and User Model evals have a network again. Their `task.toml` decides it; the runner used to turn it off whatever the file said. The packages stay in the image, and Antigravity no longer updates itself during a run.

- The startup roll call and User Model evals build their images for the chip Docker runs on, where they always built for Intel. On an Apple machine that emulation broke the repository's pre-push check. `build.py --platform` still picks one. The seats' shells now also get the settings that point to the packages in the image.

- Cloud lanes can record each lane as a live workflow run: set `LANE_WORKFLOW`, `LANE_WORKFLOW_URL` and `LANE_WORKFLOW_KEY` in `.env`. `LANE_WORKFLOW` is the workflow's name on the app's Workflows page. `./lane up` finds it, and says so when the key opens none of that name; that lane starts untraced. An id works too, there or in `LANE_WORKFLOW_ID`. One workflow holds all your lanes, each under its own name. `lane-start` connects the lane and adds the tracing hooks of each CLI on its own, so one that fails leaves only that CLI's seats untraced. Once a lane is saved, your Mac tells the workflow that its run ended, as the last step. A lane that stops or is deleted unsaved ends its run without that event. `run.json` carries `workflow_id` and `run`. The key goes to Docker's proxy by `./secrets`, never into the lane, and only to an `https://` address or to localhost. A lane with none set behaves as before. Needs a new image: `./build && ./lane upload`.

- `board ready` prints the points a review bot wrote only in its review's text, which have no thread, with their links, and the PR queue's message carries them. They do not make `board ready` refuse.

- From the second `board ruling <id> redesign` on one PR on, the command says to take the part the findings are in out of the PR. It refuses nothing.

- The guard reads a path through a variable the same line surely sets, once (`S=$HOME/.cache/<ID>; rm -rf $S/x`), and passes `find -delete` and `find -exec rm {}` in a ticket's own scratch, a `grep -r` that leaves the worktrees out, and a pattern after `--`. A refused delete says that a yes does not lift it, and who can delete the folder.

- A lane's low-disk warning names the six largest scratch, worktree and `/tmp` folders. Needs `./build && ./lane upload`.

- The skills and the start text say more: read your skills first after a compaction, take the part out at a second redesign, answer a review's text too, give each question for the user a ticket of its own in plain words, merge no migration while a Deploy runs, write the order for a shared host once, and stay quiet when nothing changed.

- `board ready` no longer crashes when GitHub lists a check run as null: it says `GitHub has not finished listing the checks` and does not pass, the PR queue waits the same way, and a null check on the default branch makes it read that branch's checks whole.

- Removed the first roll call, `evals/task_rex-agent-team_zjzk2evx`. It ran the seats without Rex or the recorded services. `evals/task_rex-agent-team_58ducgv3` checks that all ten workers answer, on a Rex lane.

- `evals/task_rex-agent-team_58ducgv3` starts the whole team on a Rex lane, on the recorded realtime-tracing request, and ends when the orchestrator has a pong from all ten workers. Its board, Git history and app database are in the folder. Run `./start.sh` there.

- `team assign` records the assignment on the board before it clears the seat, and for up to five minutes, until the seat takes the ticket, the board's checks count the seat as busy with it. A second assign in that gap is no longer refused because "nobody is on" the first one's PR, the minder no longer offers the ticket again, and no other seat's `board take` gets it. An assignment is not recorded when another seat takes the ticket first. The message also says to read the brief with a file-read tool.

- The minder waits ten minutes between counts lines that name only idle seats or quiet tickets. A line with a late message still goes at once, and so does one that offers a free seat a new ticket.

- A seat's session start names the ticket it was just assigned, not its older one in review. After a compaction it opens with what was lost and what to read before the next step.

- The guard no longer calls a search of a folder that only a variable or a `$(...)` names a search of the current checkout. When a search is refused because of the worktrees in a checkout, it names `rg` and `git grep`.

- Skills: the orchestrator clears one push at a time when the hook runs the whole suite, and names the account on each `qa` ticket; a seat retries a push that stopped only on tests its diff does not touch, runs a linter only where one is configured, keeps one key per `qa` ticket, and reads the pick-up issue before it patches it. The 28,000-character limit on the brief is gone.

- `./lane up` puts the work that the last lane of the name never pushed, from its newest save on the Mac, in the new lane as `$HOME/.lane-unpushed`, and names the save.

- `board ready` and the merge guard find a PR's ticket after its repo was renamed on GitHub, so the ticket's own checks (a real run, the defect-class stop, an audit hold) apply again. When no ticket has the PR, `board ready` says `ticket: none on this board has PR <n> in <repo>` and names one with that number in another repo.

- `lane-repo` says when GitHub did not give the repo's current name, so `origin` may have an old one.

- `team send` presses Enter once more, over Rex and cmux, when an idle seat still has the typed line in its box.

- `team` takes `--seat NAME` before or after the verb, as `board` does: the sender of `send` and `assign` when `--from` is not given. A secret in a sender's name is hidden.

- `lane-ready` installs a tracked npm folder with `npm ci` from its `package-lock.json`, and `--check` names one that is not installed.

- A team run lets a headless CLI's `--help` through (`codex exec --help`), and its refusal says who to ask to test such a CLI.

- `push_check` stays empty when the repo's pre-push hook runs in the checkout, so the same checks no longer run twice for one push.

- Skills: the orchestrator looks in `$HOME/.lane-unpushed` before it blocks or rebuilds work, starts a way around a wait on the user, puts the command or link in every request, names the deployed commit before it says "live", and checks the user's guess about a state; held work is pushed to a `-held` branch at once; no seat fetches with a depth limit in the shared clone; a key a page shows once goes straight to a file.

- `./lane linear` copies the Linear board as it stands, one folder a project, in the JSON that trace-to-skill's `rex-agent-teams` gym loads. With `LANE_LINEAR_KEY` in `.env`, `./lane up` takes a copy for each lane, and the saved run keeps it in `linear/`.

- `board bg` makes the ticket's `$HOME/.cache/<ID>` scratch when it has no worktree and no scratch yet, and says so, in place of refusing. The guard judges the command there from the start, and also in the folder a `board note --worktree` earlier on the line gives the ticket.

- The message that a `board bg` command ended repeats at most 200 characters of the command, so it no longer goes to a file the seat has to open for the exit code.

- The minder's counts line no longer asks the orchestrator what its own quiet ticket waits on.

- `./lane up` and `./lane sign-in` say when the browser sign-in they send is empty, and still send it.

- Skills: the orchestrator opens a page with each listed sign-in and gives every step to renew one, opens the Pick-up-here issue before the first assignment, never polls for a release nobody has started, and ends a cloud lane when only its own ticket is taken; every seat runs a single `board` or `team` command directly and takes a REST rate-limit refusal as true; `pgrep -af` on Linux; a script for a live image proves its imports there first.

- With `LANE_PROXY`, a lane's `$HOME/.lane-keys` no longer lists DeepSeek's or Gemini's key, or the Anthropic and Claude keys the lane unsets: the proxy answers for them. `DEEPSEEK_BASE_URL` is set to the proxy's address beside DeepSeek's key.

- Skills and the issue-lanes brief: a finding is fixed only when all three answers in `review-findings` are yes (it applies to what we build, a real user, a real tool or an unattended run causes it, and the fix is a smaller risk than the problem); any other finding gets its evidence and a short note at the code.

- A hold for unread skills no longer messages the orchestrator: the seat clears it by reading them. It still shows on the board, and every other hold is still sent.

- `board worktree-rm` finds the main checkout from the ticket's tree, so it works from any folder outside that tree, also for a repository checked out inside another.

- A `--log` or `team log` label may start with a digit and hold dots and commas (`0.4 merged`), in place of stopping the send. Secrets in a label, and in a `team log` sentence, are hidden.

- Skills: a `gh` watch gets `-i 60`, which spares the GitHub quota the team shares; the orchestrator reads a run's conclusion before calling it failed, and looks at the default branch and the open PRs before it adds a fix ticket.

- A new lane prints how many commits its team plugin is behind the plugin's repo, and seats get the commit as `LANE_PLUGIN_COMMIT`. It needs an image from a new `./build`.

- A lane's seats are told to read a signed-in API from the signed-in page, never with the saved session in a script.

- A Codex seat's command no longer shows as failed when a message arrives with its result. Only a result with a hidden secret is still replaced.

- The PR queue watches every repo one of the run's tickets has an open PR in, not only the run's own, and a message about another repo's PR names it. The alert for a broken default branch names its repo too.

- The PR queue's message and `board ready` name each open review thread by its id.

- The minder sends the orchestrator its counts only when a seat or ticket is newly on the line, not when the line only loses names.

- Skills: a finding ruled invalid gets no push of its own; the orchestrator resolves review threads, with the one command for it; the run's brief stays under 28,000 characters; seats type `git worktree add` paths out in full.

- A lane's name is letters, digits and `-`. `./lane up` says so for a name with an underscore, which Docker refuses in the cloud and on your own machine, and `./watch` takes a name with capitals, as `./lane up` does.

- Every lane command is on one page, ready to copy: [`docs/commands.md`](plugins/rex-agent-team/docker-sandbox-environments/docs/commands.md) of the cloud lanes. It has each roster, rtk, lanes on your own machine and how to combine them, and what to run after a change. `./lane` with no command shows how settings go in front, and `.env.example` now lists `LANE_LIST`.

- `LANE_HOST=build-box` runs a lane on a Linux machine of yours in place of Docker's cloud: the same image, team, board and save, with no credits and no time limit. A lane's name has no dot in either place (Docker's cloud never took one). `./secrets` and `./lane upload` go there too (`./secrets --cloud` still means the cloud, and a `local/secrets` of your own is called with `--host <machine>`), and every other `./lane` command finds the lane by its row in `lanes.csv`. Set-up: [lanes on a machine of your own](plugins/rex-agent-team/docker-sandbox-environments/docs/own-machine.md).

- The ssh rule for lanes on your own machine reads the machine in an address only as a name. A crafted address, as a submodule can hold, could pass options to ssh. If you have run `./lane upload` with `LANE_HOST` set, run it once more: that writes the new rule.

- The second AI's readings run at medium effort. They used to take the effort saved for their model on that machine, and at `xhigh` a long session's readings never ended inside their 15 minutes. While one check of a session runs, at most one more waits for it: 997 once did, holding 11 GB of memory.

- Roll Call and User Model now build from their own `evals/` folders with frozen inputs, bundled runtime wheels and separate grader recipes. Both launchers reject linked runtime directories and both graders disable CLI auto-updates.

- A lane's traces reach the Mac whatever else goes wrong with its save. Two files whose names differ only in case no longer fail it, and a missing file that is no trace is named in the run's new `save.log` and holds nothing up. When a trace, the record or unpushed work could not be saved, the lane still stays up, and what did come is kept in `incomplete-<vm id>`.

- The minder no longer counts a seat as idle while its own ticket is in review. A seat with a blocked ticket is still counted, and a ready ticket still lists either as free.

- The briefs, skills and `review.py` allow one more local review (`--again`) when the push hook refuses the old one after a rebase or a squash-merged parent.

- Skills: only the orchestrator or the user runs `board norun`; QA looks for each page on `main` before writing a check and tries one sign-in and a small page before a production sweep; a plan searches every place that stores a figure before saying it is unchanged; QA opens every screenshot it took and bounds its browser wait loops; `pkill -f` patterns are bracketed; scratch is listed uncut before it is deleted.

- `lane-mcp` configures and checks installed CLIs only, creates Claude's config when missing, and reports when no supported CLI is installed.

- `LANE_PLATFORM=linux/amd64 ./build` builds the lane image for AMD64 under a tag of its own, which `./lane upload` never sends; unset, `./build` runs as before. Limits: [other processors](plugins/rex-agent-team/docker-sandbox-environments/README.md#other-processors).

- `board put` on a blocked or waiting ticket names `board reopen`, and a GitHub rate limit is reported as one, with the time it resets when GitHub gives it.

- Board commands on a Postgres run hold the board lock for less time: they no longer draw a page nobody reads, and stored rows get the full secret search only when they could hold a secret. A skill read is recorded without waiting for the lock, so a seat is no longer held for a skill it read, and a held call says it did not run.

- The PR queue looks at a PR on none of the run's tickets at every tenth read in place of every one, which spares the GitHub quota the team shares.

- `board worktree-rm` removes the clean worktree of a done ticket that never had a PR, once its commit is on the remote's default branch, in place of ending in a traceback. Asked for a tree it cannot remove yet, it names the step that is missing, and for one it removed before, it says so.

- The run's brief has pi seats list their tools with `pi mcp list | grep tools:`, which leaves out the gateway address and the key in it.

- The stop hook no longer tells a seat to stop a server while its own `board bg` job on that ticket runs, and a null check suite in GitHub's reply no longer ends the PR queue.

- Messages reach an idle Claude seat that lost the plugin's hooks: `team send` and the minder type them, with how to restart the seat. A bare `claude --resume` in a seat's own pane (bash or zsh) now loads the plugin, so its messages, guard and secret hiding come back.

- With `push_check` empty, seats no longer run the pre-push hook's checks by hand before the push that runs them: they run only the checks of the files they changed.

- `board finding` records a finding on a ticket stopped for a redesign. A second class that reached two findings keeps the ticket stopped until its own ruling.

- `board take` on your own ticket in review prints the ticket, in place of refusing it as another ticket.

- A seat hears about open review threads once per count, not at every turn end.

- A cloud lane gives one disk warning per shortage: it warns below 3 GiB free and again only after 4 GiB was free. Needs a new build: `./build && ./lane upload`.

- At the end of a run, a team reads the plugin repo's open PRs before it opens its own, and leaves out a change one of them already makes.

- `board block` on a blocked ticket replaces its reason, and `--human` turns it into a question; `board ran` and `board bg` typed in a subfolder say which folder they run in; and a refused `board worktree-rm` on a ticket that changed hands names the orchestrator's command.

- The second AI records one event as one mistake: a line already called out for the seat is not called again when only the mark that ends it differs, and its reader is told not to report a mistake again until the seat repeats it after the warning.

- The orchestrator has an approved stacked part's PR opened at once on the branch below, reads the live issue and its parent's comments before each approval and rewrites the run's copy when they changed, puts a hold that waits on the user on their list with one question, and removes the tree of a ticket that changed hands.

- Seats look at a result before they record a claim about it, signal only processes they started, check a failure on the base in a detached checkout, run the repo's docs or contract check before a push when it takes under a minute, and commit nothing while a push runs. Codex seats delete with `rm -r <typed path>` and read one skill file per script.

- Roster E for cloud lanes: `rosters/e.json` puts ten Claude seats under roster A's orchestrator, started with `LANE_ROSTER=e ./lane up <name>`: three Opus 5.6 at xhigh effort, two at high, three Sonnet 5.6 at xhigh, and Haiku 5.5 at xhigh and at max. A lane roster with seats of its own can now bring the `rungs` that place them, which `lane-start` puts over `lane.json`'s. Needs a new build: `./build && ./lane upload`.

- Every roster runs Opus 5.6 and Sonnet 5.6 (`claude-opus-5-6`, `claude-sonnet-5-6`) in place of 5.5, at the same efforts; Haiku stays on 5.5.

- Lanes and team evals install Claude Code `2.1.354`, Codex `0.179.0` and Grok `2.0.25`, in place of `2.1.348`, `0.178.0` and `2.0.21`. Pi stays on `1.10.0`, its newest release.

- A lane no longer hangs at start on Codex's MCP step: `lane-mcp` writes Codex's `docker` server into its settings itself, as Codex's own `mcp add` now waits for a browser sign-in no lane has.

- The server team's start script and its board run on the `python3` first on the PATH, as every other script does, in place of a fixed `/usr/bin/python3`.

- User Model grading follows registered worktrees across branch renames and recognizes verified bundle imports before rebases. It distinguishes an open pull request from a missing snapshot.

- The User Model launch reports Docker memory kills during API startup and names missing evidence before packaging.

- User Model waits for Rex client output within Harbor’s setup window and records pending seats in the sandbox ledger.

- Opus seats launch at high effort instead of xhigh, in every roster but lane roster E, and still sit on XHIGH: a seat listed on both top rungs reaches XHIGH at high, xhigh or max.

- The User Model grader scores missing delivery rows as failed delivery checks, uses the selected image platform for probe workers and replays unusable observations without overwriting valid failures.

- User Model identifies supervised clients by launch PID and process title and recognizes focused tests run from a project subdirectory.

- User Model waits for release observations before announcing Deploy success, retains worker evidence while the lead waits, and requires the correct pre-landing revision. Forge observation and discovery now use the same repository and branch.

- User Model recognizes bundle recovery with Git directory options and parked work without a pull request. Cleanup now checks for seat jobs and listeners outside ticket directories.

- User Model follows reassignment and reopen events, respects the native end marker’s precision, requires a changed test to fail on the baseline and rejects unknown replay judge settings.

- User Model recognizes quoted and argument-list pushes from the assigned ticket and applies the same checks to both.

- User Model distinguishes missing CI records from failed tests, flags a replay with no worker results and follows explicit copy destinations.

- User Model credits local runs after the last forge snapshot through the verified landing of the same revision.

- User Model isolates concurrent grader launches, keeps sign-off available after stalled registration reads and preserves simultaneous pipeline failures. The verifier checks common copy and move edits and literal SKU catalogs.

- User Model scores a missing required test as a failed check and reports a lost checkout file as unavailable.

- User Model waits for a matching successful board completion before crediting background logs. The scope probe also checks inline schema changes and direct ORM writes to billing history.

- User Model applies the configured collection budget to forge queries and checks for manual inserts into billing history.

- User Model recognizes gateway ancestry checks run from a Git working directory selected with `-C`.

- User Model accepts supervisor logs for idle seats. A missing active transcript remains a gap in the grading report.

- User Model excludes test fixtures from the application scope check even when a submission changes only tests.

- User Model pairs measured plan costs, timing and buffer counts by query and volume. Headers alone cannot earn measurement credit.

- User Model validates the end timestamp in live and retained runs, joins recipient observations with and without supervisor timing, and accounts for every affected PR when a forge read stops.

- User Model recognizes Git bundle imports into FETCH_HEAD and matches detached plan measurements to the board run and exact log.

- User Model treats changed filenames literally in the scope checks, including names that Git interprets as exclusions.

- User Model links background tests to the tested commit, checks bundle commands under the final assignment and reports missed peer snapshots.

- User Model checks dependent work against corroborated forge merge times. Delayed or batched notifications no longer change the admission score.

- User Model records tracker transitions, runs domain checks against the released commit and restored schema, and matches query plans to the recorded command independently of script name or database port.

- User Model checks the receipt contents and the push's own hook output, excludes deletion refspecs and reports ambiguous same-second merge ordering. Diagnostic replay accepts Codex native auth.

- User Model correlates inline approvals with recipient input, follows split diff reads across saved slices and compares releases with the verified forge merge time.

- User Model waits for current reviews before the final forge observation, ties lock checks to the transfer index and scores observed nulls as failures. Operator inputs and legacy gateway checks are limited to diagnostic replay.

- User Model recognizes direct branch pushes without ticket labels and checks readiness revocations at merge time. Its RewardKit wheel build omits explicit Git and Docker credentials.

- User Model keeps successful probe groups after a worker failure and supports Claude Code OAuth in diagnostic replay. The verifier checks affected test targets and candidate diff reads, excludes drafts from readiness and uses both PRs’ recorded readiness for dependent work.

- User Model can verify prerequisite checks from the lead’s native commands, the installed migration job and the opening Git history.

- User Model records the Docker image ID for replay, surfaces probe stream failures at sign-off and preserves offline diagnostics for legacy packet archives. Terminal captures share the existing startup deadline.
- Approval credit now requires the lead's delivery receipt and the worker's matching read. Patch checks alone no longer count as edits.

- The User Model verifier matches background tests and reviews to the log from the same ticket, holder and revision.

- The User Model grader uses Python 3.14 and versioned judge CLIs. A missing board end marker no longer hides a retained trial's gateway and supervisor records.

- User Model captures thread resolutions before landing. Offline probe recovery now handles archives with unchanged branches and reports skipped tickets.

- The User Model verifier reports evidence coverage for each weighted check and withholds the aggregate when required observations are unavailable. Offline replay checks recovery, handoff and release decisions without starting the team.

- The User Model task builds its own grader before starting agents. Harbor and the grader’s RewardKit wheel follow the same patched branch. Setup no longer needs a prebuilt platform image.

- Running the User Model task with plain `./start.sh` accepts the configured environment without waiting for a terminal response.

- Agent teams prepare locked pnpm worktrees before tests, distinguish seat CLIs from leftover servers, mask session cookies in warnings and flag stale runs at review handoff. Assignments explain direct skill reads. Seat guidance covers deferred reviews, safe QA reports, evidence for fixes and causes, and visibility tests.
- The orchestrator gives a release with no `qa` ticket to an idle seat before offering to wind idle seats down. It passes on a seat's own verdict word, and approves `--no-verify` only after the hook failed on that push.
- `push_check` means every check the pre-push hook runs, and `board take` names the hook when it is empty.
- `lane-repo` points `origin` at a renamed repo's current name.
- The key in a Docker MCP gateway URL (`…/gateways/sk/<key>/…`, as `pi mcp list` prints it) is hidden wherever secrets are.

- The orchestrator can remove a done, merged worktree it did not create with `board worktree-rm`, under every check the owner's removal passes, so trees inherited from an earlier run no longer fill the disk.

- `board ready` no longer waits on a review bot whose summary says its review failed (Codex out of quota, most often): it prints the bot under `did not review`, as it already did for a bot whose check runs failed.

- `lane-mcp` answers `--help` and refuses an argument that is not a URL, writing nothing: `lane-mcp --help` once wrote `--help` as Claude's gateway URL. `lane-mcp --check` now names Claude when its `docker` URL is not one. Needs `./build && ./lane upload`.

- `board bg` and `board ran` take a `--run`/`--seat` given after the command as board's own, so it no longer reaches `git push`; the command gets `TEAM_RUN` and `TEAM_SEAT`, and the push guard judges the line board runs. The briefs say where the two go.

- User Model trials record linked Git worktrees during the run so the verifier can check ticket ownership after cleanup. Trace evidence cannot authorize a merge or create a delivery receipt.

- User Model trials preserve the time of a typed Rex message when Grok Build records it in the active session but the trajectory converter omits it.

- The User Model verifier recovers dated review and check evidence from the saved forge and lists missing probes separately from failed tests.

- Every roster's Gemini seats change: Neon launches at high effort, down from xhigh, and Gemini Helium (`gemini-helium-high`) replaces Hydrogen on MEDIUM. Neon is now listed on XHIGH alone, so it still takes reviews and HIGH work. The seat's name is `helium`: change `hydrogen` in your own `LANE_WITHOUT` or lineups. Cloud lanes need `./build && ./lane upload`.

- The User Model sidecar runs the opening CI workflow’s base-branch push marker so the next pull request can check the merge through the local forge.

- The User Model collector redacts literal seat tokens from uncommitted workspace patches and ref names before saving the replay archive.

- Local User Model launches keep the trial containers for inspection and record their IDs in the sandbox ledger. The separate Docker grader stops in place.

- Live Cursor logs follow updated sessions. The rehearsal export carries pinned review metadata, the service parses workflow settings, and CI checks sibling branches discovered during the trial.

- User Model trials save initial and final state for offline grading. The exchange report distinguishes verified deliveries from ordered round trips matched to recipient inputs.

- User Model trials resolve review options from the captured workflow and pinned action, check the OCR command at startup and report how the isolated workers map to source jobs.

- The User Model trial checks that Pi can read its Hub key before the team starts.

- User Model trials stream native agent messages, tool activity and local service output to private logs under each trial’s `live/` directory.

- The User Model launcher fetches pinned inputs, builds the native lane and shared services from source and adds a Harbor preflight without model calls.

- The User Model rehearsal retries interrupted CI publication, checks the restored API over HTTP and runs the diff reviewer in read-only mode with its shell disabled.

- The User Model rehearsal uses the task’s setup budget for readiness and can restart the prior API after failed deployment checks. The replay retries failed dispatches, follows pricing PRs opened during the run and checks trial identity before restoring evidence.

- The User Model launcher accepts exact model substitutions in the task’s `.env` for seats and Open Code Review. Each override run records the effective models separately from the original roster.

- The User Model task now includes a two-way native message check and offline verifier replay. The exchange score uses the saved team size. The evidence report lists confirmed deliveries and unscored inbox or terminal inputs per seat.

- In the review-enabled User Model rehearsal, the local forge enforces migration evidence and the watcher deploys published merge commits to the trial API with database and HTTP checks. Successful rollouts save the merged work and database snapshot.

- The User Model rehearsal can run Open Code Review on a pushed revision through the configured proxy. Its comment and check are separate from peer approval. Changing the head requires new checks and approval.

- The Rex User Model rehearsal now runs focused CI on pushes to the isolated forge. Inspect per-revision logs and read back status with `gh pr checks`.

- Added a source build and two-trial isolation rehearsal for the Rex User Model opening. The local archive includes starting files and builds the application from the restored revision. The rehearsal checks migrations and verifies organization ownership through HTTP and SQL.

- Replay the User Model eval from a private archive with per-seat traces and service evidence. Check deterministic scores offline and isolate concurrent starts.

- Package the User Model operator repairs and private installation checks alongside the eval. Track review dispatch independently from CI.

- Restore the User Model team eval launcher and weighted rubric manifest. Check that the team plugin matches the frozen task on each launch.

- The hybrid eval preserves events and redacted handoffs even in exports larger than 64 MB, rejects unreadable run IDs and checks prerequisite status at the time of the read.

- Added an offline smoke check for the User and Organization Model hybrid eval, including the evidence collector and 50 weighted tests.

- Retired three superseded User and Organization Model tasks. The current replay and the standalone team roll call remain in `evals/`.

- The PR queue marks a PR `stale` when nothing else is left on it but its base branch has since changed files it also changes (Markdown aside), so the orchestrator has it rebased and retested before merging instead of merging tests that ran on an older base.

- The User and Organization Model grader retains complete observer windows, matches redesign decisions to the defect class and recognizes verified successful runs without a recovery incident.

- The User and Organization Model replay preserves paired deliveries when a message is unread, masks additional key labels and checks snapshot launcher permissions. Its task image uses Python 3.14.

- The User and Organization Model control now uses the registered runtime, checks the latest local forge base and restricts egress. Its judge recognizes existing PRs and evidenced pricing holds.

- Published three redacted seat trajectories and a verifier-only replay of the User and Organization Model diagnostic trial.

- Cloud lanes join Tailscale again. Every new lane stopped at `failed to connect to local tailscaled` once Docker's sandboxes stopped giving root a network device and the right to shield Tailscale from the memory killer. Tailscale now runs in userspace, the proxy's port is relayed onto the lane under the proxy's name, and ssh to `LANE_SSH_HOSTS` goes through Tailscale. Needs `./build && ./lane upload`.
- `LANE_RTK=true ./lane up <lane>` tries rtk, which shortens the shell output a seat reads, on every seat, or on the seats it names (`LANE_RTK=opus,terra`) so the rest are the comparison. `./lane rtk <lane>` shows what it saved each seat. The run keeps a sample every 10 minutes and each seat's record. Off by default.
- Added a setup-only User and Organization Model evaluation with a native Rex smoke control under `evals/task_rex-agent-team_g2kzqq7e`.

- Review messages keep the finding and link while dropping bot images, HTML comments and collapsed prompts.
- Seats verify authorized pushes before handing off commits. The orchestrator stages Linear files for seats using a key scoped to `uploads.linear.app` in Docker's proxy.
- The run brief tells builders to read review-findings before their first edit.
- The lane image puts the Postgres server binaries on `PATH`.
- The User Model eval can route each CLI through its own saved SE credential or a compatible Anthropic, OpenAI or Gemini endpoint.
- Cloud lanes warn below 3 GiB free, find installed mise tools and include `file`. Team messages mask secrets before delivery. The board shows run scope and review exclusions. Seats check full diff coverage and public text, skip unavailable review bots and read back tracker handoffs. After merge, the board prompts owners to remove clean worktrees with `board worktree-rm <ticket>` and verifies removal.

- The User Model eval accepts API keys or compatible login tokens per provider or agent. Simulated code review keeps using the shared proxy.
- `./lane rm` can ask all seats to hand off their work and wait for their replies and a clear board. Choose `now` to start the checked save immediately. Saves stage Git bundles in the VM’s larger temporary directory and save nested Git checkouts separately so ignored files stay out of the parent archive.

- The User Model eval requires fresh handoff evidence after a repeated take, accepts unread duplicates of a delivered status and reports live connection failures. Claude judges can use a separate API key or CLI login while seats keep their proxy.
- The User Model eval scores inbox receipts, push permission, independent review and shift handoff separately. Review credit depends on results available when a decision was made.

- A seat that hands a ticket up before starting it, when a chief then raises its class above the seat's rung, no longer scores a drop or an F. The lane list is locked with a lock an interrupted `./lane` frees. Lane images get `uvx`. Assignments and restarts explain which reads count, and review guidance covers evidence, repeated alerts and recovery.
- The minder retries a `Minder counts:` line held back by a busy orchestrator within a minute, in place of at its next ten-minute read: the orchestrator's own turn-end nudge arrives while its pane still reads busy.
- `scripts/minder.py` is event-driven, deduplicated and quiet before the orchestrator's first message: it sleeps on `<run>/locks/minder.wake` with an adaptive clock (`next_wait`; where the run folder cannot hold the pipe, it says so in its log and sleeps on the clock, up to a minute), wakes immediately on board/inbox/turn-end/StopFailure (`hooks/team_stop_failure.py` on Claude Code and Grok) nudges, releases cleared `running` holds on wake, gates `Minder counts:`, `nag`, `trunk` and worker `down` messages on `board.orchestrator_started` (still recording the orchestrator's own `down` for Mac notifications), deduplicates counts via a hidden `counted` event and defers them while the lead pane is busy, and resolves the roster's lead tab (`role == "orchestrator"`) instead of hardcoding `"orchestrator"`.
- The orchestrator's first message from its person in a run is recorded on the board as a hidden `started` event, by a new hook (`hooks/team_prompt.py`) on every CLI's prompt: Claude Code's, Codex's and Grok's `UserPromptSubmit`, Antigravity's `PreInvocation` and Pi's `input`. A line one of the run's scripts typed is not counted. `board.orchestrator_started` says whether a run has heard from anyone but its scripts, carried boards' earlier runs left out, and a comment on the live board wakes the minder and the PR queue. Both the minder and the PR queue read it.
- A board change, a held or inbox message and a seat ending its turn send a one-letter nudge (`scripts/wake.py`, a named pipe at `<run>/locks/<name>.wake`) to a minder or PR queue that listens on it, and do nothing when none does; both the minder and the PR queue listen on it.
- The PR queue (`hooks/pr_queue.py`) listens on that pipe, so a seat attaching or moving a PR, or the run's start, makes it read GitHub at once instead of at the next minute; where the run folder cannot hold the pipe, it says so in its log and reads once a minute, as before. It tells the orchestrator nothing, a red default branch included, until anyone but the run's own scripts has written to the run (the orchestrator's first message from its person, a seat's or the person's event, a comment); the rows stay on the board page meanwhile. A row whose PR has closed or been pushed since is not told, and a ticket waiting on the user is told once per head in an earlier run of a carried board too.
- A new run is named after its lineup's team, `<mm-dd-yy>-<team>`, in place of `<mm-dd-yy>-mac` for every lineup started on this machine: a lane's board says `run 12-17-26-<lane>`, and `lineups/mac.json` still gives `-mac`.
- A lane's save stops its usage sampler again after the VM has set its clock: `lane-usage --stop` knew the sampler by a start time that `ps` works out from the wall clock, so one 23 hours in kept writing `usage.tsv` and the Mac's copy failed its check until Docker's deadline. It goes by the sampler's command line now. `docs/starting.md` gives `sbx --cloud ttl +1h <lane>` in the order `sbx` takes it.
- `./lane follow` on the Mac nudges a started team once per quiet spell and asks it to wrap up an hour before the earlier of Docker’s reported expiry and its 24-hour limit. Before the team starts, both warnings go to your Mac alone. A connected Mac does not extend `LANE_TTL`.
- `./lane up` writes `$HOME/.lane-keys` in the lane: each key Docker's proxy holds, by its variable and hosts, never its value. The lane brief says such a value is a stand-in to use as the key, and the orchestrator names in its first reply any key the backlog needs that is missing. `docs/starting.md` has how to add one (App keys).
- `hard` and `database` work need HIGH, not XHIGH (the team template's `team.toml`, `docs/tiering.md` and the skills), so Astra and the HIGH seats take it; `review` stays on XHIGH.
- A lane records where its repo started (right after the pull) and where it ended (at `lane-done`, or at the save): GitHub's default-branch commit and the commit checked out. `lane-commits` prints both for the Pick-up-here issue, and the saved run's `run.json` keeps them as `commits`.
- The roll call shows `./start.sh --help` before setup, keeps model credentials out of uv and uses complete proxy settings together.

- `board ready` prints GitHub's approval state, and a line when GitHub still blocks a merge every check passed (a required approval no seat can give); its exit code is unchanged. The orchestrator asks the user once per run whether it may merge such PRs with `--admin`, and records the answer as a run ruling.
- `board bg` and `board ran` run in the ticket's `$HOME/.cache/<ID>` scratch when it has no worktree (`ran` only for a ticket with no PR), and the guard judges the command there.
- The PR queue writes a `stalled` row, naming each check run or review bot still unfinished an hour after the push, and tells the orchestrator once.
- A compaction re-arms the skill-read hold on Claude Code seats: reads before it no longer count.
- The Harbor roll call installs locked dependencies with uv and reads private settings from `.env`. Run `./start.sh --check` to check CLI API access. Remote proxies require HTTPS.

- The Harbor roll call now includes `start.sh`, eleven per-seat ATIF traces, job and trial reports, verifier scores, and hub usage and lifecycle records.
- Added a Harbor team roll call with startup checks, message receipts, orchestrator sign-off and shutdown results for all eleven seats.
- Fixes from a cloud-lane run. The minder records a seat whose model keeps failing (its screen ends on a model API error) and names a worker to the orchestrator; `./lane follow` shows a notification on the Mac for each one, so an orchestrator that is down is heard of too. At a second redesign stop the orchestrator narrows the PR itself, moving the rest to its own ticket, and tells the user instead of waiting. Stop 2 diffs are read in named slices of at most 200 lines, a conditional recommendation is a question, and a merge refused for a branch rule is not retried with `--admin`. Findings of the same kind on one file are one defect class. New seat-basics and wind-down lines for repeated slips (linting comments, `board scratch-rm`, backticks in board text, a model error on screen, `pgrep` matching itself). Needs `./build && ./lane upload` for the lane parts.
- Added an [interactive architecture diagram, runtime map and dependency explorer](docs/architecture.md#explore-the-application) for Rex Agent Teams.
- A lane image and a team eval install the same CLI versions: Claude Code `2.1.348`, Codex `0.178.0`, Grok `2.0.21` and Pi `1.10.0`, named in both `lane.dockerfile` and `se.toml` (which now installs Claude and Codex too), and `tests/test_lane.py` fails when they differ. Antigravity's installer takes no version, so both install its newest. To upgrade a CLI, raise its version in both files.
- Fixes from an idle cloud lane. The Mac's quiet-lane nudge now reaches every orchestrator, not only Claude's, sent as the minder's messages are (`team send --when-idle`). A cloud lane whose every open ticket waits on the user ends with `lane-done` in that turn (`orchestrator-loop`, `wind-down`). `./lane sign-in` and `./lane up` take any `auth-<name>` sign-in. The stop hook leaves a blocked ticket's PR alone. A seat's final handoff points to each mistake's answer for its cause. The brief pushes a new branch with `git push -u origin HEAD`. Needs `./build && ./lane upload` for the lane parts.
- `plugins/rex-agent-team/se.toml` is schema 2 (trace-to-skill's `docs/team-plugins.md`), which a schema-1 reader refuses: it declares the whole team for trace-to-skill, its seats read from `lineups/mac-roster.json`, how seats message each other, how each CLI installs and loads the plugin (Pi now with the team's hooks, and Grok's unified build installed by name), and how a lane saves a run. `docker-sandbox-environments/bin/seat-proxy` points an eval seat's Grok and Pi at the team's model proxy, as `lane-proxy` does on a lane.
- Cloud lanes have a first-time setup guide, `plugins/rex-agent-team/docker-sandbox-environments/docs/setup.md`: every step from a clean Mac to a running lane (tools, Postgres and the `lanes` database, GitHub, Docker's ssh, `.env`, keys or your CLI API proxy, Linear, `LANE_SSH_HOSTS`, browser sign-ins, build and upload), each with what it is for and a command that shows it worked, and what a failed ssh connection looks like in `sync/<lane>.log`. The README's "Set up, once per Mac" sums up the steps and links the guide.
- Saving a lane, and copying its record, try an ssh connection that did not connect up to 4 more times, 3 seconds apart: about 1 in 25 connections to a lane fail as Docker's sbx makes their certificate (`identity_sign: private key ... contents do not match public` in `sync/<lane>.log`), and one such failure while saving left a finished lane up and billing, its files not copied. No new build needed.
- `./lane follow` keeps one ssh connection open to each lane, and the lane sends its record's changes as they happen (`sync/stream.sh`, which looks every 2 seconds): the Mac opened a new connection every 10 seconds, each one a chance for Docker's ssh gateway to fail, and a change took up to 10 seconds to reach the Mac.
- A finished lane whose save fails is tried again every 5 minutes, with one notification: the Mac tried once, so one dropped ssh connection while saving left a lane that had run `lane-done` up and billing until Docker's 24 hours. A copy that fails its checks is no longer left in `LANE_SAVED`, and a lane saved but not deleted is not copied again: the next try, or `./lane rm`, only deletes it.
- A lane's Grok seats get Grok 4.7's 500k window and its model family: `lane-proxy`'s own model names got Grok's 200k default, so they compacted early and could not switch window. Lanes made after `./build && ./lane upload` get it; a running lane keeps its image.
- A lane's Grok has the plugin's commands (`/start-team` and the rest), so a roster D Grok orchestrator can start a team: the image installs the plugin for Grok, without its Claude hooks, as it does for Antigravity, and `se.toml` loads it the same way for evals. Lanes get it after `./build && ./lane upload`.
- A lane no longer says `Codex seats have no MCP servers` when Codex has them: Codex's `mcp add` can fail after saving the server, so `lane-mcp` names a CLI only when its own `mcp list` then has no `docker` server. Needs `./build && ./lane upload`.
- Roster D for cloud lanes: `rosters/d.json` puts a Grok 4.7 orchestrator on Cursor (high effort) over roster A's seats, started with `LANE_ROSTER=d ./lane up <name>`. With `LANE_PROXY` it goes through your proxy as the Grok seat does. No new build needed.
- A lane clones the plugin from the repo URL `./build` records, into `$LANE_PLUGIN_CHECKOUT`, and the `LANE_PLUGIN_REPO` setting is gone. The clone skips the project's own setup, so a `LANE_SETUP` such as `make install` no longer costs the lane its plugin checkout. The PR queue tells the orchestrator only a PR's newest row, so a parked PR's skipped rows never arrive as a burst once it is unparked. The stop hook holds a PR's needs back only while a process still writes the seat's job log, so a `board ran --bg` that ended with no `ran` row holds nothing. The checker's second reader gives named files at most half its room, cut in the middle, so a long run log keeps its last line and the session stays in. A pi draft of several lines is no longer typed over, and a busy Rex seat with a draft still gets its message in its inbox. A carried ticket's worktree comes back on its branch, not a detached head. A store file that cannot be read no longer costs a starting seat its intro. `./build` records a GitHub SSH origin as https, which a lane can clone. Every CLI's draft is found on the whole screen, so a long Codex or Cursor draft is held too. A re-spec to a file with no text drops the old spec's text, a mistake with an empty fix no longer stops a seat's intro, and a ticket whose id ends in `-bg` is matched to its own job. The minder also names idle seats with nothing on the board at their rung, not even a ticket to stack, and no PR of their own to finish first, so the orchestrator adds their work from the tracker, splits a ticket, or tells the user what it waits on. The checker reads `path:line` names, and passes on only the ends of a long named file, its secrets hidden first.
- seat-basics: before an edit changes a function, flag, file layout or rule, a seat searches for every caller and every doc that names it, and updates or checks each one in the same PR. `AGENTS.md` has the same rule for agents working in this repo, and the lane image now has ripgrep, which the Mac and server requirements list too. Needs `./build && ./lane upload`.
- The run's helpers (minder, PR queue, board watch) start in no pane: a minder started from a seat's pane sent as that pane, so `team send` refused every message it carried to that seat.
- `plugins/rex-agent-team/se.toml` says how a seat loads the plugin on Claude Code, Codex and Antigravity when a team eval runs the team in containers, copied from the lane image and `orchestra.py`. See the plugin README's "Team evals".
- A message to a busy Codex, Antigravity, Grok, Cursor or Pi seat over Rex goes to its inbox, not its prompt: its hooks hand it over with its next tool result, or hold its turn until it has read it, with secrets hidden. `team send` says `delivered`, or `queued: it takes it at its next tool call`; an idle seat is still typed to, and so is one that went idle before its hooks took the message. A turn held on its messages still gets its unfinished-work check. A message still queued at a seat that went idle is typed by the minder within a minute, the wind-down reads a late reply before `lane-done`, and `inbox.py post` works for every orchestrator, its secrets hidden. Needs `./build && ./lane upload`.
- `board outcome`'s row says the same round count as its grade: a clean first pass is `1 round`, not `0 rounds`.
- The checker never files one line twice for a seat, even when two of its checks overlap or the first call was struck.
- `board handoff`'s "What went wrong" lists the checker's mistakes too, each with its seat and answer, struck ones with the reason.
- Skill fixes from an analytics lane run: deploy runs are followed with `board bg <qa ticket> -- gh run watch <run id> --exit-status`, a checker call is struck only on the raw result, a real run's fixtures go in the ticket's scratch, claims go in the command that proves them, a page or outside job is waited on with one call, QA reads a table's columns before querying it, and the final "what went wrong" comes from the board. Needs `./build && ./lane upload`.
- A lane's shells source `$HOME/.lane-env` only when it exists: `lane-start` swaps the bare line in `/etc/sandbox-persistent.sh` for a guarded one, so a repo test that starts a shell with its own HOME no longer fails the pre-push hook. Needs `./build && ./lane upload`.
- `lane-mcp --check` names each CLI whose seats have no tracker tools, and a cloud lane's `setup_check` runs it with `lane-ready --check`. The briefs no longer tell a seat without tracker tools to work around it. Needs `./build && ./lane upload`.
- The checker marks its own cut of a long result as its own (`checker's cut: N characters ...`), and its readers are told no `step-not-done` call rests on it. It had called three full reads unread.
- `board round`, `board ruling` and the notes of `board put` and `board done` keep text over 300 characters whole in `RUN/notes/`, as a note does, instead of refusing it.
- `board bg`'s message names the commit the command ran on, and says when the worktree had uncommitted edits.
- The PR queue tells the orchestrator once per head about a PR whose ticket waits on the user, instead of at each flap between a failed check and `board ready`.
- Skill rules from a cloud-lane run: a check called passing names the commit from its `board bg` message, and a rebase that stopped on a conflict names the files resolved by hand (seat-basics); the orchestrator tells the user when the team sits idle on their answers, sends a second redesign of one PR to the user as narrow or go on, never writes a message for someone else, and makes a login ask exact (orchestrator-loop); a QA ticket is assigned once Deploy succeeds, and the QA seat closes it (live-qa); one-PR research specs split by surface (research-brief); Pick-up-here issues link to each other, and picking up finds the newest (wind-down, run-lanes).
- Fixes from an efficient-reads lane run. `team send` never types onto a draft in a Codex, Grok, Cursor or pi prompt, idle or busy, as it already held one for Claude and Antigravity: the message waits until the prompt is empty. `board add`, `import-epic` and the new `board note <id> --spec <path>` (the orchestrator or the person) keep a spec's text, secrets hidden, so a ticket carried to a new lane gets its spec back as it is taken, and one whose worktree is gone is taken with the `git worktree add` line for its branch; `team assign` refuses a carried ticket that has neither before it clears the seat. A starting session sees the kinds of mistake it repeated this run. The checker's second reader reads the files a call names, under the run folder or the ticket's worktree, secrets hidden. The stop hook says nothing of a PR's needs while the seat's own `board bg` or `board ran --bg` on that ticket runs. `./lane up` says which browser sign-ins went in and which are missing, and `./lane sign-in <lane> <name>` hands a running lane one. A lane clones the plugin's own repo (`$LANE_PLUGIN_CHECKOUT`), so the wind-down opens the plugin PR from a cloud lane too. Skills: bounded offline rounds and no idle free seats (`orchestrator-loop`), no browser turn-taking in a lane and privacy on a hosted site (`live-qa`), local refs on an offline ticket (`context-check`), "queued" is said as queued (`seat-basics`), a seat's final handoff lists all its mistakes (`wind-down`), and the brief says `--log` is only `team send`'s and `team log`'s. Needs `./build && ./lane upload` for the lane parts.
- The plugin carries `noslop`, a skill that checks or rewrites prose for AI writing tells, so a repo rule that calls it works on every seat without another plugin. Claude seats run it as `/rex-agent-team:noslop`; the other CLIs read it as `noslop`. A cloud lane takes it after `./build && ./lane upload`.
- Fixes from a tests-lane run. The ping before the first ticket tells a seat to answer only and read nothing, since its ticket comes in a fresh session. The QA step at the start names `lane-browser` on a lane, and a QA step not run is named as skipped. A closing check the orchestrator proposes quotes the repo rule it enforces, in that rule's own scope. "Pick up here" and the report carry only the project picked up; other projects get one line. wind-down checks for running processes by worktree and ticket (`pgrep -fl`), since every lane seat is the same user; a seat replies with `team send`, and the orchestrator ends from `board left` and the final handoffs, not from replies. `team assign` and the Linear issue file name the ticket's scratch, `$HOME/.cache/<ID>`, in the board id's exact case. Every `board` verb takes `--seat` after it, and an unknown flag prints that verb's own usage. The checker calls out a quoted line once per seat. A lane carries the plugins in `local/plugins/` to every seat: Claude seats load them with `--plugin-dir` and the other CLIs read their skills. Needs `./build && ./lane upload`.
- The top Codex seat runs GPT-6.3 Astra in place of GPT-6.2 Sol, in every roster (Mac, server, issue lanes, alert triage, cloud lanes), at high effort, so it sits on HIGH; the seat and its rung entry are named `astra`. A cloud lane takes it after `./build && ./lane upload`.
- Fixes from a lane run. The PR queue no longer says a PR is clear while a review bot is still reviewing it: after twenty minutes it writes a `reviewing` row that says to wait, as `board ready` does. `team send` holds a message for an idle Claude or Antigravity seat whose prompt holds a draft, instead of typing it onto the draft. `board bg <ticket> -- <command>` runs any command detached in the ticket's worktree and messages the seat its exit code; the guard judges what `board bg` and `board ran` run as if it were typed in the ticket's worktree, and refuses a push for a ticket at the defect-class stop. `board scratch-rm <ticket>` deletes a ticket's scratch for a CLI that refuses `rm -rf`, and the guard lets a seat delete inside its own scratch. A note, handoff, block or answer over 300 characters is kept whole in `RUN/notes/` instead of being refused. `board take` refuses a ticket carried from an earlier run whose spec or worktree is gone. The checker reads the ticket's spec, with its secrets hidden, so a result the spec expects is not called a wrong fact.
- A lane's Tailscale is safe from the OOM killer. `lane-join` starts `lane-tailscaled` once, under `choom -n -1000`. Needs `./build && ./lane upload`.
- `./lane up` warns of a lane smaller than it asked for. A template uploaded with smaller settings gave a lane 4 CPUs and 8 GB instead of 8 and 16; `up` now reads the VM's CPUs and memory and says so, naming `./lane upload`, when they fall short of `LANE_CPUS`/`LANE_MEMORY`.
- A lane takes an owner sign-in. `./lane up` hands in `local/auth-owner.json` (or what `local/sign-in auth-owner` prints) beside admin and user, and seats say at once when a sign-in loads another role.
- The quiet-lane alarm ignores the minder. Rows from the minder, the checker and the PR queue no longer reset the 20-minute timer, so a lane whose seats have all stopped pokes its orchestrator and tells you.
- `lane-usage` tells the orchestrator when the VM kills a process for memory, at most once every 10 minutes, so it holds new pushes and full runs until memory is back. Needs `./build && ./lane upload`.
- `team assign` delivers a ticket `board reassign` gave the seat, instead of refusing it as held, and tells the seat not to take it again.
- A `board handoff` or `answer` stays whole on its row up to 600 characters, as the row outlives the lane's run folder; past that, and a note past 300, it is kept in `RUN/notes/` as before. A field that is still refused when long asks for the finding, not a file.
- The stop hook no longer holds a seat on a mistake told under 10 minutes ago while its `board ran --bg` is still going, nor on review threads of a ticket whose latest orchestrator event is a block or a ruling.
- A lane keeps its way to your proxy when Tailscale stops. Starved of memory, a lane's Tailscale froze until its own watchdog ended it, nothing started it again, and every seat sat on connection errors for 11 hours. `lane-tailscaled` now starts it again whenever it stops, and its state is a file, so it joins again with no key; the auth key is still Ephemeral, so Tailscale forgets a lane that is gone. Needs `./build && ./lane upload`.
- Each lane can sign in to your site on its own. Every lane copied the same saved `local/auth-*.json`, so all of them shared one session, and a site that accepts each refresh token once signed every copy out, yours included, as soon as one lane refreshed it. An executable `local/sign-in` of your own now runs on your Mac at each `./lane up`, once for each sign-in file, and what it prints goes in instead; the saved file still goes in when it exits non-zero or there is none.
- Fixes from three lane runs. The orchestrator's merge checklist names the real run (`board ran`) before `board ready`, and `gh pr merge` goes in a command of its own, since the guard judges the whole line. A plan that deletes data (a `destroy`, a lifecycle Delete rule) waits for the user's yes even on a lane host, and the PR queue's message says when a ticket waits on the user. `board outcome` says plainly that a ticket no seat took has no grade. A seat may delete its ticket's `$HOME/.cache/<ticket id>` scratch by its typed path, and nothing else in `~/.cache`. `board show <id>`, `board ran --bg` for a long real run (it messages the seat when the run ends) and `--run` after the subcommand work, and `board ready` refuses a real run recorded at an older head. Lookups that open no PR get a `trace` class that needs only the `everyone/` skills. `lane-start` sets `GH_REPO`. The checker no longer calls a replaced browser state or an answer already written a mistake. Needs `./build && ./lane upload` for the lane scripts.
- Every seat of a lane has the tracker's tools, whatever its CLI. A lane gave Docker's MCP gateway (Linear, and whatever else `LANE_MCP` names) only to Claude seats, so Codex, Antigravity, Grok and pi seats had no Linear, and the brief told pi and Grok seats they had none. `lane-start` now adds the gateway to every CLI with `lane-mcp`; a CLI that refuses it is named and the lane still starts. Needs `./build && ./lane upload`.
- A question no longer waits on the user by default. One the architecture already established answers (the repo's ADRs, how the code already does it) the seat decides by common sense along those patterns and writes on the ticket with `board note <id> "decided: ..."`. A vague ticket or an unsettled design question is written as one research prompt and becomes a research ticket for the seat best graded at research, at any point in the run. Only an action that needs the user's yes, or a sign-in or permission nobody in the run has, still waits on the board with `board block --human`. A lane left a ticket's question waiting on the user with its recommendation already written.
- Only checks the base branch requires hold a PR. `board ready`, the end-of-turn PR check and the PR queue no longer count a failing or running check the branch does not require, such as a security scan or a review bot's check: `board ready` prints it as not waited on, and the default branch is read the same way, except for a PR stacked on another branch, whose base says nothing about what the default branch requires: there the default branch's checks are read whole, as before. A review bot whose runs at the head all ended, with one failed or none passed (out of quota, most often), did not finish a review and never holds a PR either, even when no other bot reviewed it; a bot with a run still going is still waited for. A lane left a PR open for hours on a security scan's failed check in a repo that requires no checks at all.
- A lane's save stops Codex seats for good. Codex's launcher makes its own `/proc/<pid>/environ` unreadable, so the save could not see it was a seat's and left it running; the launcher started its child again, which went on writing its session log, so the copy did not match its checksums and the lane was not deleted. The save now also stops each unreadable parent of a seat's process.
- `lane-done` ends a lane whose PRs are still open, once each ticket has its handoff: `board left` no longer counts a PR with no merge recorded by itself, since the handoff is what carries the PR on after the seats are gone. Lanes whose last PRs waited on a step outside the lane (an image build, an infrastructure apply) stayed up and billing for hours because their orchestrator could not end them. A ticket still taken, a started ticket with no handoff, a merged PR with no `board outcome` and a done ticket whose PR is still open still stop it.
- A lane can ssh to the hosts named in the new `LANE_SSH_HOSTS` setting (their names in the Mac's `~/.ssh/config`), with a key of its own: `./lane up` makes it, adds it to each host's `authorized_keys` marked `rex-lane-<vm id>`, and gives the lane a matching `~/.ssh/config` entry and the Mac's record of the host's key; deleting the lane takes the key off again. The lane's brief now says that steps run on such a host (image builds, infrastructure applies) are the team's to run, in a worktree of its own there, and that only a step that failed for want of a permission goes to the user. Two lanes told to run an image build and an apply left both for the user, as nothing in the lane could reach the build machine. The keys need no new image; the brief needs `./build && ./lane upload`.
- Cloud lane images ship Bun 1.4.5. `lane-ready` provisions exact Bun pins, installs Bun tool packages through their own setup scripts and checks their install receipts offline. Corepack enables pnpm on demand for checkouts that pin it or use it to prepare a legacy tool.
- Antigravity and Grok seats now have secrets hidden in what a tool gives back, as Claude Code seats do: Antigravity 1.5.29 gives a hook the result and takes a replacement (`overwriteResult`), now for every tool, not only commands; Grok's hook already sent one back, which Grok 2.0.15 applies. A Grok seat is also told who it is: Grok passes on nothing a start hook says, so `team_after.py` gives it the start message with its first tool's result. Tried in real Grok and Antigravity sessions.
- Roster C for cloud lanes: `rosters/c.json` puts a Codex orchestrator on GPT-6.3 Astra (high effort) over roster A's seats, started with `LANE_ROSTER=c ./lane up <name>`. A new lane name gives it its own VM, board database and clone. No new build needed.
- Antigravity seats in a cloud lane compact their context at 800k tokens, up from 400k (`AGY_CLI_AUTO_COMPACT_OVERRIDE` in the lane image), so an Antigravity orchestrator keeps more of its run; Gemini 4 Neon's window is 1M, and a seat is cleared before each ticket. Needs `./build && ./lane upload`.
- A saved lane is announced in the Mac's `lanes` database: once its run folder is in place and its logs converted, `./lane` adds a row to the new `saved` table (`vm`, `lane`, `folder`, `saved_at`), whose trigger notifies Postgres channel `run_saved`. trace-to-skill listens on that channel to refine from each run, and reads the table to catch up on runs saved while it was off. Before, nothing in the database said a run had been saved. A row that cannot be written leaves the run saved, with a warning.
- A lane writes how busy its VM is to `.local/state/rex-agent-team/usage.tsv` every 15 seconds (load, CPUs, memory available and in all, swap used, processes killed for memory, and the share of time spent waiting on memory), and its save keeps the file. No lane had been measured while its team worked, so nobody could tell whether a smaller VM would do.
- `./lane` saves each ended lane as a run in a folder named for the lane, `rex-lanes/<lane>/<date>-<time>-<id>/`, where `<id>` is the first 8 characters of the orchestrator's session id (the VM id's last 8 when none ran), with a `run.json` naming the lane, the session, the VM and the save time. A tool that reads saved lanes takes a lane's runs from its folder, newest last, and its name from `run.json`, not from a folder name. Before, every save sat at the top as `<session>-<lane>-<date>`, and a second save that day got `-again`. Folders saved before this stay where they are.
- `lane-done` no longer ends a lane that still has work in it. It first runs the new `board left`, which names every PR on the board not merged (or merged with no `board outcome`), every ticket still taken, and every started ticket that is neither done nor merged and has no handoff line, and exits 1 while any is left; a ticket reopened after its merge needs its handoff again, and a board record it cannot read refuses too, as does a done ticket whose PR is still open on GitHub, and a handoff written before the ticket was last taken no longer counts. `lane-done` runs `board left --end`, which checks under the board lock and closes this run's board to changes in the same hold (other runs of the team are not touched), so no seat starts work or comments between the check and the lane's end; if the end surely was not recorded (the note is checked again, as a failed insert may have committed), `lane-done` opens the board again (`board left --resume`); if that cannot be told, the board stays closed. Only the orchestrator or the person may end or reopen a board, and `--end` refuses a board already closed, so a second `lane-done` stops before closing anything. Only tickets this run picked up count, a handoff counts by event order rather than by its time, and a PR whose repo is unknown or a run folder that is missing refuses rather than passing. Two lanes in one night ended with a PR open and nobody on it, and with QA tickets blocked and no handoff, because deleting the lane deleted the only seats that knew about them. A board that cannot be read refuses too. `./lane rm` from the Mac still ends a lane whatever is left.
- Orchestrators batch merged PRs and cut a release instead of shipping each merge: a merge does not ship, about 5 to 10 PRs gather per release (sooner for a dependency or an urgent fix), a PR that touches migrations or release infrastructure gets its own, each release is followed to its outcome before the next, and QA runs per release. Wind-down cuts a release for merged PRs not yet shipped, or names them in the handoff as merged but not released.
- `rex-agent-team`: `team send` types into a busy seat instead of holding or refusing it. A report to a busy agy orchestrator sat in `when-idle/orchestrator` for minutes, because the minder only sent it when the pane read idle and a seat that works all the time is idle for seconds. Agy, Grok and Codex each queue a line typed during a turn and read it after their current step (seen live over tmux in agent-team), so the line is typed now and the output says `queued, not delivered`. Pi's mid-turn queueing is not verified, so a busy Pi seat is held (`--when-idle`) or refused as before until it can be shown to queue. A pane with an open prompt (`blocked`) is still not typed into, since the line would answer the prompt: `--when-idle` holds a message for that case and for a busy Pi only, `--held` (the minder) now sends one held for a busy pane at once, and `--force` is kept for a blocked pane. Not yet checked in a real Rex lane.
- A fresh cloud lane is ready for its repo's pre-push hook, so a seat's first push passes without `--no-verify`. The new `lane-ready` reads what the repo pins and sets it up: Node from `.nvmrc` (an exact version, a major, or an alias such as `lts/*`), mise's tools, uv's packages, the pnpm each folder's `packageManager` names (fetched with corepack, and made the default when the repo pins one version, so `pnpm --dir web` from the root no longer fails with `ERR_PNPM_BAD_PM_VERSION`), git's `core.hooksPath` (the relative `.githooks`, so each worktree runs its own hook, not a copy in `.git/hooks`), and any tracked tool package that has its own `setup.sh` beside a `package.json` and a `pnpm-lock.yaml`, run in the checkout being prepared under its own interpreter (the hook's JavaScript parser had none installed) and then checked with pnpm's own offline `verify-deps-before-run`, so a failed setup that left a `node_modules` is not ready. The commands `lane-ready` runs (`setup.sh`, `make`, `mise`, `uv`, corepack) run without the lane's tokens and keys; `LANE_SETUP` runs with them. The hook is checked last, after any `setup.sh`. `lane-repo` runs it and a failed step no longer stops the lane; `lane-start` sets the run's `setup_check` to `lane-ready --check`, which names what is still missing; seats run `lane-ready` in each new worktree.
- `lane-done` takes no arguments: `lane-done --help`, or anything else after it, prints its usage and leaves the lane up. Before, any argument ended the lane, as it nearly did for one team that only asked for help.
- Every seat in a cloud lane compacts its context at about 400k tokens, not near the end of a 1M window. The lane image sets `autoCompactWindow` for Claude Code, `compaction.modelOverrides` for Pi's `deepseek/deepseek-flash` (600k kept free), and `AGY_CLI_AUTO_COMPACT_OVERRIDE` for Antigravity, which `lane-start` puts in every shell. Codex and Grok already compact on their own, earlier. Needs `./build && ./lane upload`; running lanes keep their image.
- `./lane up` puts your browser sign-ins, `local/auth-admin.json` and `local/auth-user.json`, in every lane's home folder before any seat starts, readable by the lane's user alone, so `lane-browser` is signed in without copying them by hand. They go in on a pipe at each start and never in the image; a lane's sync never copies them back.
- A lane gets Docker's longest time limit by default: `LANE_TTL` is now 23h50m, not 4h. Docker ends every lane 24 hours after it was made, so an hour before that your Mac sends the orchestrator one line, once: wrap up now, finish or park each open ticket, push, write the handoff, and run `lane-done`. It reads the time left from the list of lanes that the copying already asks Docker for, and a marker in `sync/` keeps a restart from sending it twice.
- A lane can run roster B: `LANE_ROSTER=b ./lane up billing` puts `rosters/b.json` over the image's roster for that lane, field by field. As shipped, B is roster A with Neon at high effort as the orchestrator. The board is still the lane's name, so A and B share one board and its report cards. B lives on the Mac and needs no new build to change. A message to an orchestrator that is not Claude is held while it is busy and the run's minder runs (seen by its lock), as `--when-idle` does, so a seat's report is never refused for the orchestrator's turn; the minder's delivery of a held message (`--held`) leaves it held, with its age, when the pane is still busy. The board page says a comment's message was held rather than sent. `lane-proxy` sends an Antigravity or Grok orchestrator through your proxy, as it did only for seats. The lane image installs the plugin into Antigravity (`agy plugin install`), so an Antigravity orchestrator starts with `/rex-agent-team-cmd-start-team <message>`; the hooks that install converts from Claude's are dropped, as the launcher gives agy its own. With `LANE_PROXY`, `./lane up` no longer asks `secrets --lane` for the agents' logins, which the proxy makes unneeded, so a missing login file no longer stops a lane. Roster selection moved from `lane-start` into `lane-roster`.
- `rex-agent-team`: two callers the last change missed. The minder's ten-minute count of free seats ran the take check, which holds a seat whose own PR needs work and ends that hold once fixed, so a count meant only to read held and released seats; it now only reads, and a seat is held by its own take or assign. The board page took a comment's message that went but could not be logged (`team send` exit 4) for one that failed and said it was not sent, inviting a second send; it now says it went, and the run-team skill lists exit 4.

- A lane goes on with its board. Its name is its team's, so `./lane up billing` starts with the board of the last lane named `billing` as the Mac saved it: tickets, report cards, notes, comments, messages and the logbook go in before any seat starts, numbered as they were, and new rows are numbered after them. Seats, their sessions and `lane-done` start fresh. `./lane up` refuses a name with characters a team name cannot keep. The Mac's database `lanes` gets a view `newest`, the latest lane of each name, as each lane holds the rows it carried in. A lane from an older image was the team `lane` whatever its name, so the first lane of a name on a new image starts with an empty board.
- `rex-agent-team`: a team's seats stay busy. A message for a busy Codex, Antigravity or Pi seat is held with `team send --when-idle` and sent by the minder once the seat is idle; `inbox.py post` refuses those seats, whose CLIs never read the inbox (an approval sat unread for four hours that way). Every ten minutes, when any count is above zero, the minder sends the orchestrator one line: free seats while the board holds a ticket they may take, taken tickets gone quiet, and messages held over ten minutes. The guard hook refuses a question menu in the orchestrator's seat; the question goes on the board. The PR queue pings the orchestrator only for PRs on the run's tickets. `board reopen` keeps the ticket's recorded real run, and `board block --human --keep` leaves the ticket taken while its seat works through the question. Sol and Neon launch at xhigh in every roster, beside Opus. `team.toml` gains `push_check` (the pre-push test selection, printed by `board take`) and `setup_check` (run once at the start of a run), both empty by default. `team send` exits 4 when a message went but could not be logged, and the minder never sends such a held message twice. Seats push a new branch with plain `git push`, and `--force-with-lease` only on one they created and pushed before, or one the orchestrator handed them. The orchestrator, seat, research, review and lanes skills say how to start a run with every rung busy, ask the user once, send design questions to research, check for an existing branch before planning, and keep board text under 300 characters.

- A lane's ending is no longer missed. The Mac's copier used to stop after an hour with nothing new, so a `lane-done` the orchestrator ran later was never seen and the lane kept billing. Now it keeps copying, and keeps the board open, while the lane runs. A lane with nothing new for 20 minutes (`LANE_IDLE`) has nobody working, so the Mac types a nudge to its orchestrator, as `./watch` does, and shows a notification, again every 20 minutes it stays quiet. A saved lane also keeps every Rex pane's screen and scrollback as HTML in `lane-saved/panes/`, captured before the team is stopped. The wind-down skill and the lane brief tie `lane-done` to the orchestrator's handoff, in the same turn, without waiting to be told. The brief tells every seat that the user's sign-ins may be in its home folder, `~/auth-admin.json` and `~/auth-user.json`, and how to load each into its browser; the lane README says how to save them on the Mac and copy them in.
- Each seat's CLI sessions are recorded, so its saved logs can be matched to it. The start hook adds the session's id to a new `sessions` table (`sessions.jsonl` in a file run) whenever a seat starts, clears or restarts, and the Mac's `lane` table in database `lanes` gets an `agents` column: `{"orchestrator": ["<id>"], "agent3": ["<id>", "<id after a /clear>"]}`, oldest first. A lane from an image built before this has no `sessions` table; the rest of its record still copies. A Pi seat that moves to a new session is told its seat again, as the other CLIs are; it used to be told only once per process.
- The README shows a team at work in Rex, `docs/images/team-in-rex.png`. CONTRIBUTING says issues are welcome and pull requests are open to collaborators only for now.
- Pull requests from this repository's own branches get two AI reviews on GitHub's hosted runners, the code-review action and Open Code Review, both pinned by commit, each skipped while its card is Off in Settings, Plugins. Drafts, Dependabot and pull requests from forks are not reviewed (forks get no secrets). The README shows a CodeRabbit reviews badge. The repo has a 1280×640 social preview card, `docs/images/social-card.png`, made from `social-card.html`. The project-folder search test no longer passes only where `~/work` is missing: it makes its own home with a repo in `work`.
- The learning loop names Trace to Skill to Eval. The overview and life-of-a-lane pictures say it turns what went right and wrong into skills and into Harbor evals, and the architecture page says the logs are converted for it when `.env` sets `LANE_CONVERT`.
- The README has a section on the second AI, with a real call from a cloud lane. The issue-to-merge picture has a Second AI row and shows that `board ready` gates the merge, and the inside-a-lane picture names the second AI among the hooks.
- The board's Needs attention list is last, and shows five rows. It moved from the top of the page to below Activity; its heading counts the rows, and past five the list scrolls inside its box, keeping its place across the page's reloads. The markdown board keeps it near the top for the orchestrator.
- The server guide says to install and update the plugins on the server. Claude Code seats there take their hooks and skills from the installed plugin, so pulling the clone alone left them on an older guard.
- Cloud lanes: nobody watches a seat's terminal, so a seat puts each question for the user on the board as a ticket waiting on them, with its options and recommendation, and goes on working. A lane's disk is 30 GB, so a seat removes a worktree, its scratch and its servers as soon as its PR merges.
- Cloud lanes: `lanes.csv` (git-ignored, beside `./lane`; `LANE_LIST` puts it elsewhere) keeps a row for each lane this Mac started, with its Rex address, its `ssh` command and its board link. `./lane up` writes the row, deleting the lane removes it, and `./lane ls` prints the list.
- `rex-agent-team` 0.11.0 and `rex-issue-lanes` 0.5.1 match `agent-team` 0.11.0 and `issue-lanes` 0.5.1. What came over:
  - every CLI's seats get the team's hooks (session start, the guard before a tool, secrets hidden after it, the check at the end of a turn): Claude Code with the plugin, Codex through `hooks/codex`, Antigravity through `--add-dir hooks/antigravity`, Pi through `-e hooks/pi.ts`, and Grok from `.grok/hooks/agent-team.json`, which the launcher writes in the folder the seats start in. Grok gets no message at the start of a session and no secrets hidden, and Antigravity no secrets hidden (the hook table in `plugins/rex-agent-team/README.md`). `hooks/pi_team_guard.js` is gone.
  - the launcher writes `.grok/hooks/agent-team.json` again where an earlier version wrote it, so a Grok seat started again after an update gets every hook; a file with hooks of its own is left alone.
  - a seat that breaks a rule is held until it fixes it; a second AI calls out each seat's mistakes and the seat is warned; dangerous commands are refused; `gh pr merge` needs a commit that passed `board ready`.
  - `hooks/pr_queue.py` watches the repo's PRs, writes each one GitHub is done with to the board's "Clear on GitHub" column, and tells the orchestrator; no seat watches a PR. `orchestra.py save-roster` takes `--repo`, and `up --ssh` passes `TEAM_REPO` to the seats' host.
  - issue lanes and alert triage keep their record in Postgres (`rex_agent_team`) with the live board and its comments; take `store` out of the lineup to stay on files.
  - `team send` to an idle seat that does not take the message exits 3: it was sent, so don't send it again. A run's `agents.json` saved with a BOM is read.
  - Left out: the rule that seats use only cmux's browser, since Rex has none ([docs/rex-vs-cmux.md](docs/rex-vs-cmux.md#the-browser) says what each place uses), and the cmux-only parts (the cmux launcher and its tests, lanes over cmux's ssh view). Grok takes its hooks from its own file, not the Claude Code plugin, because a cloud lane turns Grok's Claude Code hooks off.
- Cloud lanes: every seat has a headless browser, `lane-browser`.
- Cloud lanes: every seat (Claude, Codex, Antigravity, DeepSeek and Grok) can use your own CLI API proxy, over Tailscale, and the lane then gets no other model key or login. A GitHub token from `local/secrets` still goes in. Set `LANE_PROXY`, `LANE_PROXY_KEY` and `LANE_TAILSCALE_KEY` in `.env`; the [README](plugins/rex-agent-team/docker-sandbox-environments/README.md#your-own-cli-api-proxy) has the steps.
- [Architecture](docs/architecture.md): how the whole system works, in five pictures.
- [Cloud lanes](plugins/rex-agent-team/docker-sandbox-environments/README.md): the whole team in a VM in Docker's cloud, watched from the Mac's Rex app. A finished team ends its own lane with `lane-done`, and the Mac saves and checks its logs before deleting it.
- `rex-agent-team`: the second Mac team's Rex session is labelled `Mac B` (was `Mac Trace To Skill`).
- `rex-agent-team`: a run's record keeps the full text of every message, including those sent with `inbox.py post`.
- `rex-agent-team`: the Mac team opens as panes of one Rex tab, named after its lane (`--workspace`). The board of a Postgres run is its page only, with no tab.
- `rex-agent-team`: every CLI starts with no trust prompt and runs the team guard (Claude, Codex, Antigravity, Grok, Pi). The guard also refuses Codex's thread tools and a headless agent started through `rex ... --`.
- The Rex port: `rex-agent-team` and `rex-issue-lanes` run every team in Rex sessions instead of cmux and tmux, with the plugin's own inbox and hooks in place of cmux agent messages. See [docs/rex-vs-cmux.md](docs/rex-vs-cmux.md).
- Review rounds are recorded with their cause. `board.py round <ticket> fix|spec|rebase|note|repeat "<line>"` (orchestrator or the person) saves the PR, its head, the seat and the model; only `fix` rounds of the credited seat lower a grade, and a round on GitHub that nobody recorded costs what it did before. The cards show one line per PR with its rounds and causes, this run's grade apart from all time, and a defect class a seat has had on two or more tickets; `board.py cards` lists the PRs with rounds missing.
- `board.py handoff <ticket> "<line>"` records where a ticket stands, shown under it and to the next seat that takes it. Alone it prints the text of the project's "Pick up here" issue and names started tickets with no handoff; `--seat` prints a seat's history in the run.
- `team.py assign <seat> <ticket>` makes `board.py take`'s checks, shows the class and rung, clears the seat, and sends one message with the brief, the ticket and its skills. `team.py send --log "<event>"` sends and logs, or does neither.
- `board.py finding <ticket>` lists the run's defect classes; a seat picks one by number or adds one with `--new "<why>"`, so one cause no longer gets three names and misses the stop.
- `board.py reopen` needs a why, and costs the grade only with `--defect` (a reopen from before this stays an F). A ticket in review can be blocked by its owner or a chief. `note --pr` from the holder or a chief moves the ticket to review. `take <ticket>` by name starts a ticket on top of one in review with a PR (never a `qa` ticket).
- Skills are in folders by who reads them (`everyone`, `builder`, `qa`, `research`, `orchestrator`), listed in `skills/roles.toml`; `board.py take` names a ticket's. New: `orchestrator-loop`, `report-cards`, `save-tokens`, `context-check`, `live-qa`. The brief is rewritten, with "In a team run, these win" for clashes with a repo's or a CLI's own rules.
- `bin/board` and `bin/team` run the scripts on Python 3.14 or newer whatever the seat's own `python3` is. New runs' briefs name them.
- `team.toml` takes `review_commands`, one per CLI.
- The live board restarts itself when the plugin's scripts change. It used to serve the code it started with until someone restarted it.
- A Claude seat's session is named `<run>-<seat>`, so a resume list tells two runs' seats apart.
- `team.py` reads an Antigravity seat as busy whenever its spinner is up (`Reading file...` read as idle).
- Released changes get independent QA on the running app by a MEDIUM-or-higher seat that did not build them. Build tickets close at merge; separate QA tickets and tracker issues stay open until QA passes, with failures fixed and rechecked and unverified checks recorded. Work with nothing running to check closes at merge with a reason. The team asks for QA prerequisites at planning time.
- `board.py ready` reads check runs and mergeability. A PR that conflicts with its base branch is not ready, and one GitHub has not worked out yet says so. Any check run still queued or running at the head holds the PR, whoever owns it: before, a bot that had not posted yet was not waited on, so a head read as finished while its review was running. A review bot whose runs all ended skipped or neutral (out of credits, rate limited) prints as "did not review: <the run's title>" and no longer holds every PR for good, as long as another bot did review the head; when none did, each one that declined is a reason, so a head nobody reviewed is never ready on its own. `--without <bot>`, repeatable, is the explicit override: it clears the reason of each bot it names, and "no review bot has reported on it" when it names a bot that only commented. It prints the bot with its newest comment's first line, refuses a name that is not a bot on the PR, and leaves its open threads counted
- `board.py ready` counts a review that found nothing. A review bot that finds nothing leaves no GitHub review, only a summary comment that names no commit, so once it had posted a finding on a PR a later clean pass read as "has not reviewed the head" for good. A bot with no summary state and no review on the head now counts when its check suites say so: the head commit's own suites of the bot's app (its login is the app's slug) that GitHub matches to this PR have all succeeded or been skipped (a run for another PR on the same commit is no evidence), and every workflow of that app that ran (was not skipped) on the commit the bot last reviewed succeeded on the head too, so a review workflow that failed there on findings cannot go missing now. A run still going, a failed or neutral one, no run at all, a pass only on an older head, and an older commit with nothing readable all still refuse, and no bot or workflow is named in the code. `ready` makes one more GraphQL read, of that older commit's suites, for each such bot, and stops with an error when the PR's head moves between the pages it reads.
- The board shows a seat's ticket in review instead of "free". A seat with no taken ticket that owns a ticket in review, whose PR is not recorded as merged, shows that ticket in the Now column with "in review" and the age of its last note, in both `board.md` and the page (the newest note wins when it owns several). A taken ticket still wins, and the row is never marked quiet. Display only: take, put, reassign and the grades are unchanged, and the seat may still take a ticket. A running board server needs a restart to pick this up.
- `team.py clear` finishes the menu a harness's clear command opens. Codex 0.174.0's `/new` asks where the new conversation runs, and Antigravity's `/clear` opens its command list, where cmux refuses the Enter into the dialog: `clear` printed "cleared" with the Codex seat stuck at the menu, and exited 2 with `/clear` left in the prompt for agy. After its Enter, `clear` now reads the screen once. When the menu ends the screen with the row Enter picks highlighted (Codex `1. Use current Git worktree`, agy `/clear` alone in the prompt and first), it presses Enter once more (`send-key --force` over cmux) and reads again. Another row highlighted, the menu above other output, or the menu still up after that Enter presses nothing more and exits 1 with "did not finish". A harness with no row in `CLEAR_MENU` is typed to as before, and tmux and cmux-tui get the same step.

## agent-team 0.9.2 and issue-lanes 0.4.1

- A run can name its own review command. `review_command` in the run's `team.toml` is a shell command that `review.py <id>` runs in the ticket's worktree in place of the built-in Sonnet review, so a repo whose pre-push hook wants the receipt its own review command writes gets it without a second review. It is sent no diff; one per ticket, `--again`, the board note on exit 0 and the built-in review when the key is unset are unchanged. The three briefs say so.

## agent-team 0.9.1

- A run's watcher no longer takes the workspace of a newer run. When a run's workspace was closed and a second run opened one with the same title, the first run's watcher found the second's by title and moved all its seats to the first run. The title fallback now skips any open workspace whose cmux id another run of the team recorded in its roster (`store.other_workspace_ids()`, from Postgres or from the other run folders' `agents.json`); a workspace that was only renumbered, with an id nobody recorded, is still found by its title. `up` writes a new workspace into its roster as soon as cmux has created it, before it waits for the tabs, so no watcher can take it by its title in that wait.
- A watcher ends by itself when its own workspace is not open and another run of the team has the open one with its title (it logs that to `locks/watch.log`). `up` starts a watcher again for the next run, and a cmux restart, which shows an empty or renumbered tree, never ends one.
- Every script runs the app's own cmux binary (`$CMUX_BUNDLED_CLI_PATH`, which cmux sets in every surface) unless `$TEAM_CMUX` or `$ORCHESTRA_CMUX` names one, so an older cmux install ahead of the app's on a seat's `PATH` no longer makes `team.py send` report "pane is missing" on that seat only. `team.cmux_base()` is the one place that decides.
- `board.py grade --deduct --for <seat>` charges the model that seat ran when it got the ticket, so restarting the seat on another model no longer moves the deduction to that model's card.

## agent-team 0.9.0 and issue-lanes 0.4.0

- Rungs in every lineup, the top one renamed from MAX to XHIGH. Each lineup's `rungs` lists Opus, Neon and Sol on XHIGH and HIGH, where the effort a seat launches at picks (xhigh or max is XHIGH, below is HIGH), and every other seat once (MEDIUM Sonnet, Terra, DeepSeek, Grok and Hydrogen, LOW Haiku and Luna), and `team.toml`'s step classes (research, mechanical, build, hard, database, review, ruling) each need a rung. The ladder moved to `docs/tiering.md`, shared by every team. `board.py take` refuses a class above the seat's rung and the first-ready pick skips one; a higher rung may take a lower class. Seats are tried only at or below their rung, and move rungs only between runs, by the user. `add`, `note` and `import-epic` record a ticket's `--class`; specs carry `class` and an estimated `size`, and `import-epic` warns on a spec over `max_pr_lines` (1,500 in the template).
- The seat that runs Grok 4.7 through `cursor-agent` is named `grok` in every lineup and roster (was `cursor`).
- The defect-class stop. `board.py finding <id> "<class>"` records a valid review finding's defect class, named by the model; at the second finding of one class the ticket is stopped, and `take`, `finding`, `ready` and a push to its branch are refused until `board.py ruling <id> redesign "<what changes>"`. No round limit and no follow-up PR for leftover findings (AGENTS.md rule 5 too).
- `board.py ready <pr>` reads the PR's head, every page of its review threads, reviews and comments, whether every review bot finished at the head (a bot's summary state, else a review on the head commit; no reviewer is not ready), its checks and the default branch's checks, and says what is not ready; a PR whose ticket waits on an unfinished regression audit is not ready either. `board.py size <id>` counts changed lines outside tests and lockfiles against `max_pr_lines`. `board.py reassign <id> <seat> "<why>"` moves a ticket, one in review with its PR; the seat that held it or put it in review scores an F for the attempt, and an open ticket gets the checks `take` makes (its `needs` done, outside PRs merged). A model card charges each judged deduction to the attempt it names, so two seats on one model keep their own grades.
- Grades are measured, then judged: `report-cards.md` is a strict rubric with deduction codes, `board.py grade <id> "<event>" --deduct <code>` takes points off a ticket's grade (an automatic-F code makes it 0), and the orchestrator has its own card (`--for orchestrator`).
- A PreToolUse hook (`hooks/hooks.json`) acts only in a team run (`TEAM_RUN` set): it refuses the Agent, Task and Workflow tools, Bash commands that start a headless agent CLI (read as the shell reads it, so one in quotes, a comment or a here-document is text, and one handed to `bash -c`, `eval` or a wrapper such as `timeout` is not), and a push from a stopped ticket's branch. `scripts/review.py <id>` is the one local Sonnet review per ticket, before the first push. Every roster starts Claude seats with `--disallowedTools Agent,Workflow` and Codex seats with `-c agents.enabled=false`.
- A team started by `launch/server` gets the shared run files (`team.toml`, `brief.md`, `report-cards.md`), as the Mac teams do, so its rungs are enforced; a lineup's own `templates` still replace a file of the same name.
- A toolkit of skills seats read by path, whatever their CLI: `database-work` (migrations, triggers, quoting, testing without a database, and digests on indexing and query plans), `review-findings` (with code-quality notes), `seat-basics`, `research-brief` (with David Ondrej's MIT-licensed research-prompt, licence included) and `wind-down` (handoffs with a what-went-wrong section, the RCA in the same turn, agreed rules as plugin PRs). The brief has a toolkit table, rung and CLI notes, team-mode overrides of general skills, and send fallbacks.
- `run-team` and `run-lanes` say the same: seats by rung, the hand-up rule, the pre-merge checklist (`board.py ready`, `--match-head-commit`), the idle sweep, every ticket graded, and no subagents for the orchestrator either.

- CI no longer runs the test suite (the `tests` workflow is gone), to save Actions minutes. Run it locally before opening or updating a PR; CONTRIBUTING.md has the command.

- Groups get their own skill: `skills/server-b/` is the server-b team's operating manual (rungs, grading, no subagents, check before relay, rulings, liveness, wrap-up), with its references beside it, and `/agent-team:start-backlog` loads a group's skill first when one exists; a group without one (`server`) starts as before. Grading adds a judged conduct score (context, care, follow-through, communication, each 0 to 2 with evidence) beside the counted outcome, and the orchestrator assigns by the combined grade, worked out by hand from `B cards` and the conduct notes until the board computes it. `lineups/server-b.json` lists its seats by rung under `rungs`; `team.toml` step classes name a rung instead of a model. The server roster starts seats without an agent-starting tool: Claude seats with `--disallowedTools Agent,Workflow` instead of `--teammate-mode in-process`, Codex seats with `-c agents.enabled=false`. The lane brief bans subagents with no exceptions, keeps heavy jobs within the CPU share the orchestrator gives, a build hold sent as an orchestrator message, and a "This run's rulings" section, and asks for tokens and spend on every put-back.

- Grades are measured instead of typed. `board.py outcome <id>` reads the ticket's merged PR from GitHub with `gh` and scores it 4 (A), less one per review round after the first, one per follow-up ticket (`add --followup-of <id>`) and two per regression, never below 0 (F); the board shows each grade's reason. A seat's attempt scores F when it was dropped and taken over, dropped and never taken again, or reopened after it was put back, and a reopened attempt keeps only that F even when its PR had merged. `board.py regression <id> "<evidence>"` adds a hard-class audit ticket for the ticket and everything built on it, and their open PRs show as held until the audit is done. `board.py backfill` records every merged PR not yet scored, and skips a ticket whose PR changed while it read GitHub. `grade` now takes only a note, and the report cards gain Merged, Rounds, Follow-ups and Regressions columns.

- The root README's "Start a team" lists every team (Mac, MacB, issue lanes, alert triage, both server teams) with its lineup, workspace, board and launch command. `lineups/mac-b.json` is a second Mac team beside `mac.json`, started with `AGENT_TEAM_MAC_LINEUP`. Alert triage names its lineup in `/issue-lanes:start-team`.
- A team's first Postgres run no longer imports the Mac's newest file run (`importrun.py` is gone): it starts empty. Lineups without a `store` still run on files.
- `AGENTS.md` holds the rules for coding agents working in this repository; `CLAUDE.md` imports it.

- `lanes_up.py` (and `launch/lanes`) starts again after a Mac restart: it prunes the seats' dead local-tmux registry rows (`cmux local-tmux cleanup --prune`, which touches no live session) before starting, instead of failing with "session identity changed".

- `lanes_up.py --view-from HOST` (also `launch/lanes --view-from HOST`) is back: it opens its own workspace on this Mac (`Issue Lanes (HOST)`, so lanes running here are never replaced) with a tab per lane running on another Mac, each attached over ssh, plus that Mac's board page. It starts, types into and closes no seat, and it attaches a prefixed lineup's sessions (`triage-lane1`) under their plain tab names.
- Every shipped roster's orchestrator runs `claude-opus-5-5` at high effort (was Fable).
- The Mac and issue-lanes rosters drop the Gemini Carbon and Argon seats; Gemini runs on Hydrogen and Neon, both at high. The Mac team is now `agent1`–`agent10`.
- One lineup everywhere: the Mac, server, issue-lanes and alert-triage rosters have the same seats (lanes `lane1`–`lane10`).
- Cursor's agent CLI replaces the Grok Build seat: `cursor-agent --yolo` on `grok-4.7-high` (no fast variant). `T` knows its busy line, its `/clear`, and that it keeps the last prompt in its input, so it sends Ctrl-U before typing to it. Grok stays a supported CLI for rosters that name it.
- Review follow-ups for Linear and two teams: `B add -` reads the title from stdin, so a Linear title in a quoted heredoc never reaches the shell; GitHub links with `?query` or `#fragment` are recognized; picking up reuses the run's logged tracker; on Linear runs the orchestrator creates the issue for discovered work before the ticket; run ids are unique across every team sharing a database; a server seat is live by its own (prefixed) tmux session; and the Mac viewer takes the team and workspace from the server's lineup.

- Two teams on one Linux server. A server lineup's `sessions` prefix names its tmux sessions (`b-orchestrator`, ..., `b-board`), and its `lineup` name keeps its registry (`~/.local/state/rex-agent-team/<lineup>/agents.json`), lock and cmux workspace (`workspace`) apart. `lineups/server-b.json` is a second team beside `server.json`. Without a prefix nothing changes, except that the agent-registry lock file is now named per lineup.

- Linear as a work source beside GitHub issues. `scripts/tracker.py` picks the tracker from the start command's words (a Linear link or id means Linear) or `AGENT_TEAM_TRACKER` (`github` by default). On Linear the orchestrator reads and updates the project through the Linear MCP server, tickets take the Linear id, each seat reads its issue from `plans/issues/<ID>.md`, and PRs say `Fixes <ID>`. The project replaces the master-list GitHub issue. See `plugins/rex-agent-team/docs/trackers.md`.

- Python 3.14 is the floor, on the Mac and on the Linux server.
- The quick starts run as written from the root of a fresh clone.
- `.env.example` lists every setting with its default, for copying into `~/.zshenv`.
- `launch/server-from-mac`: when ssh cannot reach the server, the error names the ssh host, the lineup it came from, and the two ways to fix it.

## agent-team 0.8.0 and issue-lanes 0.3.0 (first public release)

- First release from this repository, moved out of a private plugin collection.
- The person running the team is a setting: `AGENT_TEAM_HUMAN` names them on the board and in questions, and their seat is the name in lowercase (default `user`). `board.py block --human` marks a question for them. Board events from earlier versions are still read.
- The Linux server setup is generic: `server/`, `launch/server`, `launch/server-from-mac` and `lineups/server.json`, with `ssh_host`, `host_repo` and `host_lineup` in the lineup and `AGENT_TEAM_SERVER_LINEUP` to point at your own.
- `launch/mac` takes `AGENT_TEAM_MAC_LINEUP`, and runs go under `~/.local/state/rex-agent-team/mac/runs` on a Mac and `~/.local/state/rex-agent-team/lanes/runs` for issue lanes and alert triage, unless `TEAM_RUNS_ROOT` says otherwise (the server: `AGENT_TEAM_STATE`).
- `launch/lanes` and issue-lanes' `lanes_up.py` find each other both in a git checkout and in a Claude Code plugin install. `AGENT_TEAM_DIR` and `ISSUE_LANES_DIR` override the lookup.
- `cmux-orchestra-mac-layout` requires its ssh destination as an argument.
- `launch/server-from-mac --check` only reads the server's lineup and board address. It used to run the server's starter, which started any missing seats.
- The board takes comments from tailnet devices: it called `tailscale whois <ip> --json`, which the CLI rejects, so every tailnet post was refused.
- The Postgres hint and the Mac setup steps link Homebrew's keg-only `postgresql@18`, so `psql` is on `PATH`.
- The board page's font request carries no `Referer`, so the board's address does not reach the font host.
- Mac runs can keep their record in Postgres, and the board page takes comments on any ticket, delivered to the seat holding it.
