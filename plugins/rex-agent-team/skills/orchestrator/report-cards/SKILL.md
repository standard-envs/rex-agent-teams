---
name: report-cards
description: "Use as the orchestrator of any team (Mac, server, issue lanes) whenever a review round ends, a PR merges or changes hands, a regression shows, or before assigning a ticket and before stopping: what to record on the board so the report cards are true."
---

# Report cards

The rubric and its deduction codes are the run's `report-cards.md`. You record; the board scores.

1. **A round ends:** `board round <ticket> <cause> "<one line>"`. Only `fix` lowers the grade.

   | Cause | The push was for |
   | --- | --- |
   | `fix` | a real defect in the seat's own work |
   | `spec` | the spec, or a ruling, changed or was wrong |
   | `rebase` | `main` moved |
   | `note` | a nit, or a note left for a wrong finding |
   | `repeat` | a bot raising again what was already answered |

2. **A PR merges:** its outcome (a seat's PR) (`board outcome <ticket>`), then each deduction with the event that shows
   it (`board grade <ticket> "<event>" --deduct <code>`), then "Pick up here". All in the same step.
3. **A PR changes hands:** each round stays with the seat that held it.
4. **You get a card too.** Charge yourself with `--for orchestrator`.
5. **Before you assign,** read the seat's card for that kind of work, and the defects it keeps repeating.
6. **Before you stop,** `board cards` lists no PR with rounds missing.

## How a grade comes out

- A merged PR starts at 4 (A), less one per `fix` round, one per follow-up ticket and two per
  regression, never below 0 (F). A PR with no round recorded counts every review round after the first.
- An attempt is an F when the seat dropped the ticket, when the ticket was taken from it, or when what it
  put back was reopened for a defect (`board reopen <ticket> "<why>" --defect`).
- For a neutral hand-up, verify the same structured `correction` on the chief's class note and
  reassignment for this holder and attempt. Only a handoff before work to correct a rung mismatch
  qualifies. Other takeovers still earn F on both the seat and model cards.
- `board outcome` grades the seat that put the ticket back, on the model it ran then. A ticket with no
  merged PR earns no grade. A ticket no seat took in this run earns none either: `board outcome` refuses
  it; write 'no seat, no grade' in its handoff. `board backfill` records every merged ticket you missed and lists the rest.
- A follow-up is added with `board add "<title>" --followup-of <ticket>`, so its parent counts it.

## A wrong checker call

When a `WARNING, mistake N` is wrong and a result proves it, `board answer N` is not enough: run
`board wrong N "<the line of the result that shows it>"` so it comes off the card. Strike it the same way
when a record the seat made before the checker posted (a file or a board note) shows it. Then tell any
seat writing a handoff that the fact stands.

Before `board wrong N`, read that raw output, log or earlier record yourself, and quote its line. A
`board answer` written after the warning is never the proof, and a check that the PIDs or files are gone
now proves nothing about what they were.

## A regression

`board regression <ticket> "<what broke and where it shows>"`, every time. It adds a hard audit ticket at
prio 0 covering that ticket and everything built on it, and their open PRs don't merge until it is done.
Write the root cause in the same turn (the `wind-down` skill); one written only when the user asks is a
deduction on your own card (`late-rca`).
