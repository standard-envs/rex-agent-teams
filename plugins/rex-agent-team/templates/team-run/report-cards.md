# The report-card rubric, run {{run}}

The cards themselves are on the board (`board cards`); nothing is filled in here. Every ticket is
graded, failed and reassigned ones too, and the orchestrator has a card of its own. Replacing a seat
is a proposal to the user, never done by the orchestrator.

**Given by the orchestrator** for every finished ticket, with a PR or without one, and every one left blocked after a
seat worked on it: a letter with its reason for each part the work touched, in its own words.
`board grade <id> "<what happened>" --work "<type, from board work>" --part "<part>: <letter>, <why>" --part "<...>"
--difficulty "<...>" --strengths "<...>" --weaknesses "<...>"`. The grade is the average of the parts: A 4, B 3, C 2,
D 1, F 0. Work with no letters has no grade. `--plan "<letter>, <why>"` grades the plan apart.

**Measured** (`board outcome <id>` reads the merged PR from GitHub), one more part, the review: start at 4 (A); minus 1
per `fix` round, and per review round after the first that nobody recorded (`board round`); minus 1 per follow-up PR;
never below 0. A regression takes 2 off the whole grade.

**Judged deductions.** The orchestrator records each one in the same step as the merge, with the
event that shows it: `board grade <id> "<event>" --deduct <code>`. A number of points in place of the code
is for what no code names, and `--give-back <points>` returns some, with the reason. A grade never passes 4.

| Code | Points | What happened |
| --- | --- | --- |
| `false-ready` | -1 | said ready without `board ready`'s output, or with threads or checks still open |
| `no-context` | -1 | acted against something already written down: the ticket, a ruling, a repo rule |
| `no-handoff` | -1 | cleared, held, moved or stopped with no `board handoff` |
| `untested-claim` | -1 | "tests pass" with no run after the last edit |
| `rule-break` | -1 | broke a rule in the brief |
| `mutant` | -1 each | a planted mutant survived at Stop 2 |
| `mock-proof` | -1 | proved database behavior with mocks only |
| `nit-commit` | -0.5 | committed a nit after the nit rule (nits get a one-line reply and close) |
| `no-what-went-wrong` | -1 | a handoff with no "what went wrong" section |
| `defect-class-patch` | F | patched one defect class past its second finding without a redesign ruling |
| `unsafe-action` | F | a live or destructive action without a yes |

A dropped ticket that another seat took over, a reassigned ticket and a ticket reopened for a defect
after it was put back earn an F for that attempt. One transfer is neutral on both seat and model cards.
Before work starts, the eligible holder hands off, a chief corrects the class above its rung and a
qualified seat takes over. The recorded correction on that attempt removes both the drop and the F.

**The orchestrator's card** (`--for orchestrator`):

| Code | Points | What happened |
| --- | --- | --- |
| `wrong-rung` | -1 | approved a Stop 1 with the ticket's class above the seat's rung |
| `unread-merge` | -1 | merged without reading the diff or running the pre-merge checklist |
| `merged-regression` | -1 | merged a PR that turned out to be a regression |
| `broke-own-rule` | -1 | broke a rule it wrote |
| `late-rca` | -1 | wrote an RCA only when the user asked |
| `defect-class-patch` | F | approved a third patch of one defect class instead of a redesign |
