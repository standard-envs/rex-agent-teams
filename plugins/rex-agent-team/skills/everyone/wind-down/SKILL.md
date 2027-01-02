---
name: wind-down
description: "Use in a team run at every hold, clear, move and stop, and at the end, by the orchestrator and every seat: the handoff on the board and in the project, everything torn down, and the RCA in the same turn a failure shows."
---

# Stopping, for a minute or for good

Use it whenever work stops: a ticket held, a seat cleared or moved, a PR merged, the end of the run.

## Manual shutdown of a cloud lane

When the minder sends a manual shutdown request with a `shutdown-ready` command, the Mac is waiting for each seat separately. Stop assigning and taking tickets. Finish the current safe step and stop your background jobs. Follow existing approval and review rules. Verify any authorized push against the remote. Preserve blocked or unfinished work, record the branch, commit, local edits, test results, blocker and next step in `board handoff`, and run `board drop` or `board block` on any unfinished ticket so no ticket stays taken when `board left --end` closes the board. An idle seat can acknowledge immediately.

Run the acknowledgement command from this request once you are safe to stop. Stay idle afterwards. The Mac handles the save and deletion, so the orchestrator skips `lane-done` for this shutdown. If the operator cancels the shutdown, the minder clears the shutdown state and sends `"Manual shutdown canceled; resume work."` to the orchestrator.

## Each seat

`board left` is the orchestrator's end check. It lists the whole team and exits 1 while anything is left, so never
chain it with `&&`. Your own state is `board show <id>` and `board handoff --seat <you>`.

1. **Hand off.** For each ticket you hold, `board handoff <ticket> "<state; what's left; next step>"`.
   Going without is a deduction (`no-handoff`). Your final handoff names every `mistake` row of this run
   that is yours, not only the current ticket's (`board handoff --seat <you>` prints your numbered mistake rows for
   this run, or `(none)`, and `board handoff` with no ticket lists every seat's), by number with
   its state ("mistakes 8, 13, 17: answered, fixed"), and your redesign stops, one clause each. A mistake
   made in an earlier session of yours is listed as "not checked this session" unless a command in this
   session shows its state. Never copy a state line from another note or handoff. `board outcome` is the orchestrator's: ask for it.
   Before removing any worktree, preserve commits on GitHub when existing permissions, reviews
   and holds allow it. With no PR, use `board bg <id> -- git push -u origin HEAD`. If the PR head
   must stay put and a separate push is authorized, use
   `board bg <id> -- git push origin HEAD:refs/heads/<branch>-held`. Wait for the result and verify
   the remote SHA against local HEAD. Record the branch and SHA in the handoff. If blocked or the push
   fails, leave the worktree intact and report the local commits and edits for the lane save.
   Try the push first, whatever the save will hold. When a repo's pre-push hook refuses an unreviewed
   `*-held` recovery push (such as requiring a review receipt) and `--no-verify` is not authorized, do not
   retry; leave the clean worktree intact for the lane save and record the branch name and full commit SHA
   in `board handoff`. The next lane of this name gets the save in
   `$HOME/.lane-unpushed`, but nobody else does. Name the branch and the full commit id in the handoff, so it can
   be found there.
   Never upload a bundle or patch to the tracker.
   On a ticket that changed hands or a worktree created in an earlier run, ask the orchestrator to run
   `board worktree-rm <ID>` instead of running it yourself.
2. **Tear down.** List what you started (servers, databases, workers, background jobs, browser tabs)
   and show each one stopped. Before writing that nothing is running, check active `lane-browser` sessions
   and background databases in an uncut process list, and confirm every mistake row of the run is listed
   with its state. If a stop is refused, send the orchestrator the exact command; it stays
   on the list until it's down. A worktree stays until its PR merges, since its gitignored run output
   stays with it. After merge the creator confirms the tree is clean and output is no longer needed,
   runs `board worktree-rm <ID>` from the root checkout; on a ticket
   that changed hands or a worktree created in an earlier run, ask the orchestrator to run `board worktree-rm`. This
   deletes ignored files too. On refusal, keep the tree and report the path and reason.
   Use `board scratch-rm <ID>` for finished scratch. Before it, list the whole folder uncut and check your handoffs
   for files in it: a listing cut at 30 lines hid scripts that were still needed. Preserve dirty or handed-over work.
3. **At the end, what went wrong:** each mistake, yours or one you saw, with its owner and the event or
   PR that shows it. "Nothing" is a claim: check `board handoff --seat <seat>` and your review threads
   first. Leaving it out is a deduction (`no-what-went-wrong`). Each mistake of yours not struck gets its cause, fix
   and whether the fix is in place (yes, no or a plugin change) in its own `board answer <n> "<cause; fix;
   in place>"`: an answer has 600 characters of its own, and `board handoff` with no ticket prints it
   beside the mistake. Never cut a cause to fit the handoff row. A slip with no mistake row gets one
   clause in the handoff. Include every
   refused merge, refused outcome and hold of the session, and every decision the user may want to
   review (a production change on a lane host), not only the board's generated list.
4. **Reply where it is read.** When the orchestrator asks for a reply, send it with
   `team send orchestrator "<reply>" --from <seat>`. Text in your own pane reaches nobody.

Update `board handoff` at every stop and at PR open, not only at the end. Before saying nothing runs,
check with `pgrep -fl -- '[<first character>]<rest of the ticket id>|[<first character>]<rest of the worktree path>'`
(for example `'[B]ASE-1-X|[/]home/me/wt'`). The brackets stop the pattern from matching the shell that runs
it. A plain pattern always matches that shell. On Linux and in a cloud lane use `pgrep -af` with the same pattern:
`-fl` there prints only a process id and `bash`. Keep `-fl` on a Mac, where `-a` means something else.
On a lane every seat is the same user, so `pgrep -u` lists them all. Run that `pgrep` in a Bash call of its
own, and not in parallel with another tool call that names the ticket id or path: any other mention of the
ticket id or path in the same call (`pg_ctl -D <path>`, `board handoff <id>`) makes it match its own shell.

The handoff holds what you found and what is left, in words. A file in the run folder may hold more
detail, but it is deleted with the lane, so the handoff never points at it in place of the finding.

## The orchestrator

At merge, the board records the creator's removal of the tree: look there (`board show <ID>`) before
reassignment. Check `git worktree list` against the board at wind-down. Record any retained path, why it stays
and who owns it in the handoff.
At every merge, hold and stop, reconcile `board handoff` and `board left` with the project description
and issue comments. Use the tracker tools to update superseded decisions, owners and unverified work.
Redact secrets before writing and read back every saved update's text, including your own. Save a plan that
tickets cite whole, in parts if needed, or put each cited section in its ticket. Keep outstanding checks open
after merge until verified.

**"Pick up here": one issue per run, in the project being worked on** (on GitHub, the master-list
issue; on Linear, an issue titled 'Pick up here: <run>' in the run's project, made at the start with the
tracker's tools). Open it at the start, and update it at every merge, hold and stop: what is open, who has it,
what's next, what isn't verified, what went wrong, what needs the user, and every ask the user made during
the run with its state (its ticket, done, or not started and why). Read the issue's text from the tracker in the
call before you patch it, and copy the lines you replace from that result: the tracker rewrites issue links, so a
patch written from memory is refused whole. `board handoff` with no ticket
prints the text and names the open tickets with no line. When a ticket's work stops, its state also goes
on its tracker issue as a comment. Before posting or correcting a cause, compare the final control,
actual inputs, affected rows and measured outcome. Mark any unsupported explanation unverified.
Carry only this project's items. Other projects' waiting items are one line naming their own issue.
Its first line names the previous run's Pick-up-here issue on this board, and that issue gets a comment
linking forward to the new one when you open it. Never post this run's handoff on an earlier run's issue.

**The teardown list is yours.** Check it before you clear a seat and before you say "done" or "restart".

**RCA in the same turn.** When a regression or a failed ticket shows, write its root cause then, in the
first person: what happened, why, and the fix that stops it happening again, marked as in place, in a PR,
or not built. One written only when the user asks is a deduction on your own card (`late-rca`).

**Before the end:** a seat whose session died (a model or network error as its last event) gets its
handoff written by you from its board notes. At the end, read `board left` and each seat's `board handoff`.
Do not wait on replies: a seat whose final handoff is on the board is done.

1. `board cards` lists no PR with rounds missing, and `board handoff` names no ticket without a line.
   The Pick-up-here "What went wrong" lists every `mistake` row of the run that `board handoff` (with no
   ticket) prints, each with its seat, its answer and whether it was struck, not only the ones you remember.
2. Every ticket is graded, failed and reassigned ones and those with no PR too, with an event for each deduction, and
   in a lane each model has its good at and bad at (the `report-cards` skill, step 8).
3. Write each agreed change verbatim under 'Plugin change' in the handoff, with the files it touches.
4. Merged PRs that have not shipped get a release cut now (the `orchestrator-loop` skill), or are named in
   the handoff as merged but not released. Nothing is done until every released change passed QA or has
   a recorded reason that nothing runs to check (the `live-qa` skill).
5. Nothing is running, and every root checkout is clean: run `git status --short` in the main root checkout
   as well as every companion repository root before `lane-commits end` and `lane-done`, cleaning any
   untracked test or cache artifacts (such as `.vitest/`) created during the run so the root checkout ends
   clean.
6. Tell the user what merged, what is released and what is not, what QA passed or remains open and who
   holds it, and what went wrong, with the "Pick up here" link. When a seat wrote the tracker handoff,
   open the comment and description it names and compare them with `board handoff`. Restore any blocker,
   missing login or owner question it dropped, or say why it was dropped, before `lane-done`. A reply a
   seat sent after your last read is read first: make one tool call (`board left`) after the last reply
   and before `lane-done`. On a CLI that is not Claude, that call's result carries the reply.
7. **In a cloud lane** (the run's `brief.md` says it is a temporary sandbox), the handoff ends with
   `lane-done`, in the same turn as step 6, once every branch is pushed and `board left` names nothing
   (no ticket taken, every started ticket handed off; a PR still open is carried by
   its ticket's handoff). Don't wait for the user to say
   so: nobody watches the lane, and until it runs the lane keeps billing. It saves every seat's logs and
   pane, then deletes the lane. A lane where no ticket is taken or ready and every open one waits on the
   user or a release is at its end too: push every branch, hand off, and run `lane-done` in that turn once `board left`
   names nothing.
   **An open question to the user holds the lane for five hours**, from the last one asked. Answer their replies,
   ask each unasked one (the `orchestrator-loop` skill, 'What waits on the user'), then run
   `board bg <ASK id> -- sleep 18000` and end your turn. A reply wakes you: do what it opens, and start the five hours
   again if a question is still open. When the timer's message comes with no reply since, put the open questions in the handoff and run `lane-done`. The user's
   word to stop, and a message that the lane's time is nearly up, need no wait.
   Before the last update of the Pick-up-here issue, run `lane-commits end` and put its
   `start` and `end` lines at the top: where the repo started and ended, on GitHub and in the lane's clone.
