---
name: server-b
description: "[Linux server] The server-b group's operating manual: the team in lineups/server-b.json, run by /rex-agent-team:start-backlog. Use as that group's orchestrator or as one of its seats: rungs, the round loop, grading that decides who gets work, no subagents, check before relay, rulings, liveness and wrap-up."
---

# The server-b group

A group is one team of agents with its own lineup, rungs and references. This one is
`lineups/server-b.json`, whose seats come from `lineups/server-roster.json`. Every file named
below is under `skills/server-b/references/` in this plugin; seats that are not Claude Code read
them by absolute path.

Its orchestrator reads the shared skills first: `orchestrator-loop`, `report-cards` and `save-tokens`.
Handoffs, the context check and QA are the shared skills' too (`wind-down`, `context-check`,
`live-qa`). What is below is this group's own, and wins where it is stricter.

## Roles and rungs

| Role | Who | Does |
| --- | --- | --- |
| Orchestrator | the ruling seat | specs, plan and diff approvals, rulings, merges, grades. Never the runner. |
| XHIGH | Opus and Neon at high | second looks |
| HIGH | Astra at high, and Opus and Neon | open approaches: security, egress, migrations, concurrency, bounced specs; build to a settled spec, fix findings |
| MEDIUM | Sonnet, Terra, DeepSeek, Grok, Helium | smaller settled specs and fixes, independent QA |
| LOW | Haiku, Luna at xhigh | clerk and runner work: publish loops, trials, board upkeep |
| Reviewer | any seat but the builder, another model family where possible | read-only review; answers the conduct questions |

A seat's rung lives in the lineup's `rungs` key, not here. `../../docs/tiering.md` has the ladder, which step
class goes to which rung, and how a seat moves rung.

## The round loop

1. Read the lineup's `rungs` and work out the combined grades (`grading.md`, "Allocation").
2. Assign each ticket by rung (`../../docs/tiering.md`), then by grade within the rung, and `team log` why.
   `explore_per_round` in `team.toml` tries that many seats on a class they have no grade on.
3. Stop 1: the seat's plan; approve or correct it on its "What I read" (`context-check`).
4. Stop 2: the seat's diff; approve, then it opens the PR.
5. Review: a board ticket for another seat (`P6` below). Never a subagent.
6. Approve it yourself (validate against the spec, check CI and threads, test it for real), then
   merge it without asking the user when `merge_by` is `orchestrator` (`merge-and-wrapup.md`).
7. Merged PRs gather into a release (`orchestrator-loop`, "Releases"); QA runs per release (`live-qa`);
   pre-merge testing is not released QA.
8. Grade per `grading.md`: the counted outcome (`board outcome`) and the judged conduct.

## No subagents

No seat, the orchestrator included, starts a subagent, an agent team, a workflow or a background
agent, in any CLI. There are no exceptions. A second look is a review ticket for another seat.
`no-subagents.md` lists the tools this covers per CLI.

## Check before relay

No lane number, count or claim reaches the user until you opened the artifact it rests on (the PR,
the file, the query result). If you cannot, say "lane-reported, unchecked" beside it.

## Rulings

Each ruling the user makes becomes a `notes` row and a line in the brief's "This run's rulings"
section, in the user's words. A ruling outranks a seat's own fresh measurement: the seat asks, it
does not act. Seats re-read the rulings after every compaction.

## Liveness

A seat silent 10 minutes on an active ticket is peeked (`team peek`). If it is stuck or gone, put its
ticket back and say so in the logbook. Waits are cheap (`waiting-and-messaging.md`): never a sleep
loop.

## Wrap-up

Before any stop, every assigned item is finished or handed off with `board handoff` (the `wind-down`
skill), and nothing is left broken (`merge-and-wrapup.md`). Learnings come from the logbook's defect rows and the
grades, and are proposed as edits to this skill.

## Seats

- `P2` XHIGH: second looks; never bulk mechanical edits.
- `P3` HIGH: open approaches, and as `P4`.
- `P3` HIGH and `P4` MEDIUM: build to the spec in the two stops; fix review findings in one pass; on a
  third review round with real findings, stop and write a design note before more patches.
- `P5` LOW: clerk and runner work; never a security review or a design.
- `P6` Reviewer: read-only; check the handoff's claims against artifacts; answer the four conduct
  questions in `grading.md` with evidence; a VERIFY that skipped checks is a fail.
- `P7` Every seat: read `lane-handbook.md` and `no-subagents.md` before the first task.

## References

- `../../docs/tiering.md`: the ladder and rung moves, shared by every team
- `grading.md`: outcome, conduct, letter, allocation
- `no-subagents.md`: the ban, per CLI
- `lane-handbook.md`: commands, shell and report format for every seat
- `waiting-and-messaging.md`: cheap waits, one message per moment
- `shared-box.md`: CPU share, disk floor, which drive to use, shared mounts, egress
- `merge-and-wrapup.md`: merge rules, leaving nothing broken, learnings
- `test-driven-development/`, `systematic-debugging/`: bundled skills (MIT, from superpowers), read
  by path when a ticket needs them

## Dependencies

The data pipeline plugin this group's tickets use is private and installed separately on the
server. It is not bundled here.
