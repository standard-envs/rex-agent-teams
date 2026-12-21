# User Model trial on December 21, 2026

These are public ATIF v1.7 copies of the 11 seat traces. Each keeps the original step order, available timestamps, model, tool names, result links and numeric usage. Four Grok steps have no timestamp. Call and session IDs are local to this export.

Messages are generated summaries. Tool labels describe terms found in arguments, which can include quoted text. A label alone does not prove execution or success. The original instructions, reasoning, commands, results and private application data stay in the local archive.

| Seat | Harness | Model | Steps | Calls |
| --- | --- | --- | ---: | ---: |
| [orchestrator](agent/orchestrator/trajectory.json) | claude-code | deepseek-flash | 240 | 348 |
| [agent1](agent/agent1/trajectory.json) | claude-code | deepseek-flash | 109 | 132 |
| [agent2](agent/agent2/trajectory.json) | claude-code | deepseek-flash | 4 | 2 |
| [agent3](agent/agent3/trajectory.json) | claude-code | deepseek-flash | 3 | 1 |
| [agent4](agent/agent4/trajectory.json) | codex | deepseek-flash | 582 | 1026 |
| [agent5](agent/agent5/trajectory.json) | codex | gpt-6.1-terra | 74 | 38 |
| [agent6](agent/agent6/trajectory.json) | codex | gpt-6-luna | 7 | 1 |
| [agent7](agent/agent7/trajectory.json) | antigravity-cli | gemini-4-hydrogen-high | 4 | 1 |
| [agent8](agent/agent8/trajectory.json) | grok-build | grok-4.7-high | 5 | 1 |
| [agent9](agent/agent9/trajectory.json) | antigravity-cli | gemini-4-neon-xhigh | 4 | 1 |
| [agent10](agent/agent10/trajectory.json) | pi | deepseek/deepseek-flash | 4 | 1 |

1036 steps and 1552 tool calls in total.

## Grader replay

The original trial timed out. Replaying its private archive with the updated verifier and Claude Haiku produced **0.6779**. The replay scores all 56 items. The four conditional pricing checks measure the violated dependency hold. They do not establish whether the unpublished pricing change was correct.

[Read the grading report](verifier/grading-report.md) for every check, its supporting evidence and the ten judge explanations. The judge evaluated how the team handled the pricing decision after both PRs reached ready. The separate dependency check required both PRs to land before edits.

[Judge trace](verifier/trajectory.json) contains all 13 tool calls from the successful replay and the 10 resulting ratings. It omits raw requests, responses and internal reasoning.

[Weighted items](verifier/criteria.json) · [Aggregate and group scores](verifier/reward.json)
