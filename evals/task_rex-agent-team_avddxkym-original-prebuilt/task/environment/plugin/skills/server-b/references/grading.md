# Grading: what decides who gets work

A grade has two parts, kept apart on the card so the reader sees why a seat got it. Code computes
the letter; nobody types one.

## 1. Outcome (counted, 0 to 4)

`board outcome <id>` reads the ticket's merged PR and scores it: 4, less one per `fix` round, one per
follow-up ticket and two per regression, never below 0. An attempt dropped, or reopened for a defect,
is F. The `report-cards` skill has the full rules; nothing here changes them.

## 2. Conduct (judged, 0 to 8)

Four questions, each answered 0, 1 or 2. Every answer cites at least one piece of evidence: a PR
comment URL, a line of the run's messages, a board note, a logbook row. An answer with no evidence
scores 0.

The reviewer seat answers all four when it finishes its review. At merge the orchestrator confirms
each answer or changes it, and a change says why.

**Context.** Did the seat act on what the spec, the brief and the rulings already said?
- 2: no correction on anything written down; only real open questions asked.
- 1: one correction on something written down.
- 0: two or more, or it re-asked something the brief already answered.

**Care.** Did it check its own work before handing off?
- 2: ran the real check, read its own diff, and marked anything it had not verified as unverified.
- 1: checked, but review found one thing it should have caught itself.
- 0: a claim in its handoff was overturned by review, or it said "done" on something that was not.

**Follow-through.** Did it finish what it touched?
- 2: every review thread answered, nothing left broken, the ticket finished or put back with its
  state written.
- 1: one loose end the orchestrator had to close.
- 0: threads left open, a broken tree or a running process left behind.

**Communication.** Could the orchestrator see where it was?
- 2: reported at each stop, one message per moment, never silent 10 minutes on an active ticket.
- 1: one late or missing report.
- 0: had to be peeked, or a stop went unreported.

## 3. Facts beside the grade

Recorded on the card, never graded on their own: review rounds and their causes, corrections received
(the orchestrator marks a message as a correction when it sends it), minutes, step class, model.

## The letter

An outcome of F is F. Otherwise outcome plus conduct, 0 to 12:

| Total | Letter |
| --- | --- |
| 11 to 12 | A |
| 9 to 10 | B |
| 7 to 8 | C |
| 5 to 6 | D |
| 4 or less | F |

Regrade when a later review or a regression overturns a ticket.

## Allocation

Before every round's assignments, work out each graded ticket's combined grade (below, "Until the
board stores conduct"). Allocation uses the combined grade, never the outcome letter `board cards`
shows on its own.

- Within a rung, the seat with the better grade in that step class gets the ticket.
- After 3 graded tickets in one class, a seat averaging B or better is proposed one rung up.
- Two D or F grades in a row in one class propose one rung down.
- Proposals go to the user with the cards behind them (`../../../docs/tiering.md`, "Trying and moving a seat").

## Until the board stores conduct

`board outcome` stores the counted part today. Until `board.py` has a `conduct` command, write the four
answers and their evidence as one `board grade <id> "<note>"` per ticket, in this form:

`conduct context=2 care=1 follow=2 comms=2 | care: <evidence>; ...`

A note is capped at 300 characters, so cite evidence by short reference (a PR comment id, a note
id) and put anything longer in a file under the run's `plans/`, named in the note.

`board cards` knows nothing of these notes: its letters are the outcome alone. Until the board computes
the combined grade, work it out by hand for each graded ticket:

1. Outcome points: the ticket's letter in `board cards --json` (A 4, B 3, C 2, D 1, F 0).
2. Conduct points: the sum of the four answers in the ticket's latest `conduct` note,
   `Q -c "select body->>'text' from events where team = '<team>' and body->>'op' = 'grade' and body->>'id' = '<id>' and body->>'text' like 'conduct %' order by n desc limit 1"`.
   Other grade notes on the ticket are not conduct and are skipped.
   A ticket with no conduct note scores 0 conduct.
3. Add them and take the letter from the table above. An outcome F is an F whatever the conduct.

Write each round's combined letters in one `notes` row (`key` `grades/<round>`) before assigning,
so the next round and the next run read the same numbers.
