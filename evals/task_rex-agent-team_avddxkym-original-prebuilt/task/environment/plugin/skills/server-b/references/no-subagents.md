# No subagents

No seat in this group, the orchestrator included, starts another agent. That covers subagents,
agent teams, workflows and background agents, in every CLI. There are no exceptions.

Why: one lane started four subagents for a review, against the user's standing preference, and the
cost and the unchecked results landed on the orchestrator. Work that needs another mind is a board
ticket for another seat, where it is assigned, graded and visible.

## What it covers, per CLI

| CLI | Never use |
| --- | --- |
| claude | the Agent (Task) tool, agent teams, workflows. Seats run with `--disallowedTools Agent,Workflow`, which removes both tools. |
| codex | `spawn_agent`, `followup_task`, `wait_agent`. Seats run with `-c agents.enabled=false`, which removes them. `--disable multi_agent` does not. |
| agy | any tool that starts another agent or conversation. No switch removes it yet, so this rule is the only guard. |
| cursor-agent | background agents and any tool that starts another agent |
| pi | any tool that starts another agent or session |

## Instead

- A second look: ask the orchestrator for a review ticket; it goes to a seat of another family.
- A parallel job (a long test run, a build): run it yourself in the background and wait cheaply
  (`waiting-and-messaging.md`), or ask the orchestrator to hand it to a LOW seat.
- A bundled skill that says to dispatch subagents: the copies under `references/` already say
  "do it yourself in this session". Follow that.
