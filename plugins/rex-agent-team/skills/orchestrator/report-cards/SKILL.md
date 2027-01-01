---
name: report-cards
description: "Use as the orchestrator of any team (Mac, server, issue lanes) whenever a review round ends, a ticket finishes, a PR merges or changes hands, a regression shows, or before assigning a ticket and before stopping: what to record on the board so the report cards are true."
---

# Report cards

The rubric and its deduction codes are the run's `report-cards.md`. You record what happened and why, in your own
words; the board turns the points into the letter.

1. **A round ends:** `board round <ticket> <cause> "<one line>"`. Only `fix` lowers the grade.

   | Cause | The push was for |
   | --- | --- |
   | `fix` | a real defect in the seat's own work |
   | `spec` | the spec, or a ruling, changed or was wrong |
   | `rebase` | `main` moved |
   | `note` | a nit, or a note left for a wrong finding |
   | `repeat` | a bot raising again what was already answered |

2. **A PR merges:** its outcome (a seat's PR) (`board outcome <ticket>`), then each deduction with the event that shows
   it (`board grade <ticket> "<event>" --deduct <code>`, or a number of points when no code names it), then step 3,
   then "Pick up here". All in the same step.
3. **Any ticket finishes,** with a PR or without one (`qa` and `research` too), or is left blocked after a seat worked on
   it: grade the work, part by part.

   `board grade <ticket> "<what happened>" --work "<type of work>" --part "<part>: <letter>, <why>" --part "<...>" --difficulty "<how hard, and why>" --strengths "<...>" --weaknesses "<...>"`

   - **Parts.** First go through what the work touched, in the ticket and in the diff or report, and break it into the
     parts that mattered on this ticket. A page: did it follow the brief, its looks, the phone layout, light and dark.
     Data: are the numbers right, how fast is the query, is the migration safe to run. Research: is the question
     answered, how deep did it go, did it read code and real runs or only docs. These are examples, not a list.
   - **Letters.** A: nothing to fix. B: small gaps. C: real gaps. D: mostly wrong. F: of no use, or it broke something.
     Give one for what you, a reviewer or the live check saw, never for what the seat says of itself. An A needs its
     reason as much as a C. The grade is the average. A PR's review rounds are one part, which the board adds.
   - **The type of work.** `board work` lists the types every lane uses and what each covers. Use the one that fits, or
     name a new one and add `--means "<what it covers>"`. It says what was worked on ("front end", "database"), never
     how hard it was or the feature's name.
   - **A plan** the seat wrote before it built: `--plan "<letter>, <why>"`, once you have seen how it held up. It is
     graded apart from the build. A ticket that is only a plan gets parts like any other.

   Work with no letters has no grade. "none" is an answer for strengths or weaknesses. Grading again adds a new entry,
   and the newest counts, so name every part again. A ticket you did yourself is not graded.
4. **A deduction was wrong, or the seat made up for it:** `board grade <ticket> "<why>" --give-back <points>`.
5. **A PR changes hands:** each round stays with the seat that held it. `--for <seat>` grades one that no longer has it.
6. **You get a card too.** Charge yourself with `--for orchestrator`.
7. **Before you assign,** read `board work "<type>"` and the seat's card, and the defects it keeps repeating. Say how hard a
   ticket is as you add it (`board add ... --difficulty "<how hard, and why>"`), before you see how the work goes.
8. **Before you stop,** `board cards` lists no PR with rounds missing and no ticket under "Not graded yet". In a
   lane, then say what each model you graded was good and bad at over the whole run:
   `board models <model> --good-at "<...>" --bad-at "<...>"`. Every lane reads it next to what earlier runs said,
   which stays, so say only what this run showed. Then read `board work` once: where two names mean one type, put them
   together with `board work "<name>" --into "<type>"`, which moves every lane's grades with it.

## Assigning with no rungs

When the lineup has no rungs (`rungs` is `{}`), any seat may take any ticket, so what each model has done decides.

1. Run `board work "<type>"` for the ticket's type of work: every model that did it in any lane, the best average first,
   with each grade, its parts and its reasons. `board models` has each model over all types, with what it is good and
   bad at, and `board cards` has this board's. Where the user graded a piece too, their grade is half of what it counts
   as, and their reason says what they look for.
2. Match the reasons to this ticket: its difficulty, and the parts that will matter on it. A low average over hard
   tickets is not a weak model, and an average over two pieces says little.
3. Try a model with few grades on a ticket whose failure costs little.
4. `team log` which model you picked and why.

## How a grade comes out

- A grade is the average of its parts, in points: A 4, B 3, C 2, D 1, F 0. Deductions then come off it, never below 0.
- A merged PR has one part more, its review, which starts at 4 and loses one per `fix` round and one per follow-up
  ticket. A PR with no round recorded counts every review round after the first. A regression takes two off the whole
  grade. Until you give the other parts letters, the review alone is the grade.
- An attempt is an F when the seat dropped the ticket, when the ticket was taken from it, or when what it
  put back was reopened for a defect (`board reopen <ticket> "<why>" --defect`).
- For a neutral hand-up, verify the same structured `correction` on the chief's class note and
  reassignment for this holder and attempt. Only a handoff before work to correct a rung mismatch
  qualifies. Other takeovers still earn F on both the seat and model cards.
- `board outcome` scores the seat that put the ticket back, on the model it ran then. A ticket with no
  merged PR has a grade once its parts have letters (step 3). A ticket no seat took in this run earns none: `board outcome` refuses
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
