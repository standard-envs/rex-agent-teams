# Tiering: which seat gets which work

Every team reads this file: each lineup's `rungs` names the seats, and this file says what each rung
does.

## The ladder

Rungs are by what the work is, not by who is free. Opus is listed on both XHIGH and
HIGH, and the effort it launches at picks between them: at high, xhigh or max it sits on XHIGH, below
that on HIGH. Every other seat sits on one rung, whatever its effort. So the lanes a team starts are
fixed before the first ticket. Moving Opus between the top two rungs is an effort change in the
roster; moving any other seat is an edit to the lineup's `rungs`.

| Rung | Work | Seats |
| --- | --- | --- |
| XHIGH | second looks (review) | Opus at high, Neon at high |
| HIGH | judgment, design, security, architecture, database, build to a settled spec, fix findings, research that needs judgment | Astra at high, and Opus and Neon |
| MEDIUM | smaller settled specs and fixes, independent QA | Sonnet, Terra, DeepSeek, Grok 4.7, Helium |
| LOW | near-mechanical: simple lookups, data work, clerk, publish loops, renames | Haiku, Luna |

The seat named `grok` runs Grok 4.7 through `cursor-agent`; Cursor and Grok Build are one CLI now.
Reasoning levels are set in each roster and are not changed from here. With every roster as it
ships but lane roster E, whose seats are all Claude, Opus and Neon run at high, both on XHIGH, and both still take HIGH work; Astra runs at
high, on HIGH. Neon ran at xhigh until 2026-12-20 and Opus until 2026-12-21: xhigh had shown little gain
over high and cost far more usage, and high reaches XHIGH since. Neon stays
on XHIGH so a second model family can review. Until 2026-12-09 only Opus was there, and a database ticket
waited 193 minutes for it while Neon and Sol sat on HIGH. Hard and database work
sat on XHIGH until 2026-12-16; once the models on HIGH got better, those tickets queued behind two seats
while HIGH seats sat idle, so both moved to HIGH.

## Step classes to rungs

| Step class (`team.toml`) | Rung |
| --- | --- |
| research | HIGH: research that needs judgment |
| mechanical | LOW: simple lookups too |
| trace | LOW: lookups and upkeep that open no PR, never a reading that a plan will rest on, which is research; its seat needs only the `everyone/` skills |
| build | MEDIUM for a small settled spec, HIGH for a larger one |
| hard | HIGH |
| database | HIGH: SQL, migrations, triggers, locking, index and query-plan work |
| review | XHIGH, or HIGH from another model family than the builder |
| qa | MEDIUM, never the builder's seat |
| ruling | the orchestrator |

A ticket goes to a seat on its class's rung. When every seat on that rung is busy, a seat on a higher
rung may take it; a seat on a lower rung never does. `board.py take` refuses a class whose rung is
above the seat's.

The orchestrator is never the runner. Trials, prunes, CPU pinning and publish loops go to a LOW seat,
even when the orchestrator could do them faster. No seat watches PRs: `hooks/pr_queue.py` does.

Lessons that set this table: security reviews and security-critical builds on LOW seats were missed
or wrong; a XHIGH builder spent a day on bulk metadata rewrites; a HIGH seat spent a day on a
mechanical publish loop; an orchestrator running trials itself competed with its own seats; database
guards, migrations and query-plan work on MEDIUM and LOW seats grew into five-PR chains.

## Where a seat's rung lives

In each lineup (`lineups/*.json`, and issue-lanes' `lineups/lanes.json`), under `rungs`: each rung
lists `model_window` names from the lineup's roster. Every seat is listed once, except a model listed
on both XHIGH and HIGH, whose seat's `reasoning` picks between them (`board.py`'s `seat_rung`). A cloud lane's
rungs are in `docker-sandbox-environments/lane.json`, or in the lane's own roster when that has `rungs` (`rosters/e.json`).

## A team with no rungs

A lineup whose `rungs` is `{}` puts no seat on a rung, and `board.py take` refuses nobody. The orchestrator picks
by what each model has done: `board.py models` has every lane's grades by model, with the reasons
(the `report-cards` skill, "Assigning with no rungs"). In a lane that is a roster with `"rungs": {}`
([rosters](../docker-sandbox-environments/docs/starting.md#rosters)).

## Trying and moving a seat

`explore_per_round` tries a seat on a step class it has no grade on, at or below its own rung, never
above it.

A seat changes rung only between runs, and only on grades (`grading.md`):

- Up one rung: after 3 graded tickets in one step class, a seat averaging B or better is proposed one
  rung up.
- Down one rung: two D or F grades in a row in one class.

A move is a proposal to the user, with the cards that support it. The user edits the lineup's
`rungs`; the orchestrator never does.
