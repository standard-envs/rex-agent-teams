---
name: live-qa
description: "Use for a team ticket of the qa class, and by the orchestrator when a release is cut: access first, the list of what nobody has checked, the released app itself, the result on the ticket and in the project, and what closes the ticket."
---

# QA after release

## The QA seat

You are on MEDIUM or higher and did not build the change. This is a check of the running app, so
there is no code and no PR.

1. **Access first.** Open the page signed in, before anything else. Use the user's open browser: your
   own tab, theirs left alone, yours closed at the end, one seat at a time. In a cloud lane every seat
   has its own `lane-browser`, so seats do not take turns; only a timed measurement another seat's load
   would skew takes turns, and the ticket says so. `lane-browser` writes snapshot YAML files and output under
   `$HOME/.cache/lane-browser/$TEAM_SEAT/` — read them there and never run `find /`. If it isn't signed in,
   block the ticket on the user (`board block <ticket> "<what is missing>" --human`), tell the orchestrator, which
   asks them in Slack, and do the checks that don't need it. Owner-only pages need the owner sign-in (`auth-owner.json` in a cloud lane). When it
   is missing, or a page the ticket needs refuses it, block that part `--human` once and check the rest.
   A check of production logs or the database needs its route from the brief's `Where things are`. When it is
   not there, ask the orchestrator before you plan, and do the checks that need no route.
2. **The list.** Start from each PR's "not verified" list and the ticket's goal. Before you write a check, search
   `origin/main` for each page it names: one run's list asked for a page that no longer existed. Before sweeping a
   production list across sign-ins, try one sign-in and one small page first.
3. **Check the released app.** Merged, green and mocked are not QA. Offline scratch probes under
   `$HOME/.cache` never substitute for verifying the live or real execution path: record what was actually
   exercised separately from what remains unverified, and stop rather than stacking overlapping offline
   scratch probes when the real environment is blocked.
4. **Before you name a cause,** list every source you counted from and any you didn't.
5. **Write it on the ticket and in the project:** the release, what you did, what happened, what you
   couldn't check. Every spec item marked `NOT CHECKED` or `FAIL` in `plans/<QA>.md` must also appear in the
   tracker comment, `board handoff`, and orchestrator message. Before a verdict, list every screenshot you took and open each one, or name the unopened ones on
   the ticket. Record the console verdict and the visible-content verdict separately. A failed console
   criterion keeps the ticket open until it is fixed and rechecked on a released head, even when the page renders.
6. **Pass closes the ticket.** A failure adds a fix ticket and keeps this one open; a missing
   prerequisite or a check you could not run blocks it.
7. **Keep it isolated.** A login or key a check needs goes in the ticket's scratch, through the CLI's
   own config-home variable; check where it wrote before the first call. Before the one allowed paid
   call, apply every header or flag the tool's help says the check needs. To take a key the page shows once,
   write it straight to a file in the ticket's scratch with `lane-browser eval` and its `--filename` option
   (`lane-browser eval --help` shows the form), after one trial run on harmless text. Make one key for the ticket
   and use it to the end: a site can limit how many a user may make in an hour, for every seat signed in as that
   user. When it refuses one for that limit, tell the orchestrator and do the checks that need no key. Never print
   the file, and never put a key in a label, a name or a URL. If a key shows on the screen, revoke it at once and say so.
8. **Report safely.** Compare safe pass/fail fields with the spec. Catch authenticated request failures
   inside the probe before logging. Emit only the sanitized step, status and error category. Never print
   headers or exception dumps. A diagnostic change alone proves no fix. Repeat the reproduction against
   the deployed repair and name any conditions you could not verify.
9. **A wait step is done when its state shows.** A step that waits on something (a job, a projection, a
   rebuild) is marked done only when a result shows that state (a 'still updating' flag read back as
   false), not when the job it follows succeeded. A wait loop inside `lane-browser run-code` has a fixed maximum: a
   failed request never gets a status, and one loop waiting for every status hung for about 12 minutes.
   `lane-browser run-code` runs in Node's ESM context (`require` is undefined — use `await import(...)` or
   plain Playwright/DOM APIs and write files from the shell — and `fetch` has no page origin or cookies, so
   use `page.evaluate` for signed-in API reads), and browser checks use `lane-browser` rather than importing
   `playwright-core` directly. Scroll lazy-loaded page sections into view or open their tab before waiting on
   their content.
10. **Read a table or log format before querying it.** Before the first query of a database table or a service's
    internals, list its columns or read its schema once, and query only names it printed. Before a bounded
    live log query, read the repo's logging middleware or formatter for the target route to confirm the exact
    event name and fields, verify the UTC date window against `date -u`, and print sanitized stderr (never
    only its byte count) on any non-zero exit.
11. **A checker mistake on a verdict:** re-read the spec before you change the verdict. When the spec
   stands, answer with `board answer N` and the spec line.
12. **Write the result on the tracker issue yourself.**
13. **Privacy on a hosted site.** Record the role, the path without ids, counts and visible state only.
   Never print or paste ids or parts of them, task labels or snapshot text into notes, logs or the
   tracker; select elements by structure and count.
14. **Keep results apart.** Browser closure, server cleanup and pending responses are separate results,
   and so is whether a named command timed out or returned an error. Test the sanitized output path
   before the hosted run.

## The orchestrator

- **At merge,** close the build ticket as usual. A merge does not ship, so it does not start QA.
- **When you pick a release's commit,** before its image build, add one QA ticket for it:
  `board add "QA: <release>" --class qa --needs <the build tickets in it, comma separated>`
  (a QA fix reuses the QA ticket it came from). It holds the release's deploy watch (`board bg`), and is an
  internal ticket for the same tracker issues, which stay open. **Once Deploy succeeds,** assign it with
  each PR's acceptance criteria, the environment, the verified route or tab navigation path (or tell the
  seat to check the app's routes and tabs before navigating, rather than guessing URLs) and what it needs;
  never before, when there is nothing to check. QA runs per release, not per merge. Ask the user at once for anything missing.
- **A server has no user's browser:** QA that needs one goes to a Mac seat.
- **On pass,** the QA seat has closed the QA ticket (step 6); you close the tracker issue. **On failure,** block the QA ticket on the fix
  ticket, then reopen it and repeat QA after the fix releases.
- **Nothing runs to check** (docs, rules, tests or skill text alone)? Record why on the tracker issue and
  close it at merge, with no QA ticket. A release made only of such changes still gets its one QA ticket,
  for the deploy watch, closed with that reason once Deploy succeeds.
- A run older than the class needs the template's `[steps.qa]` block copied into its `team.toml`.
