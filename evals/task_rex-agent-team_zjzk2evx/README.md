# Rex team roll call

[Task](task/task.toml) · [Instructions](task/instruction.md) · [Judge criteria](task/tests/rubric/quality/judge.toml) · [Scores](gate.json) · [Messages and inbox receipts](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/exchange.json) · [Startup and shutdown](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/startup.json)

This Harbor eval checks plugin registration across eleven CLIs, ten individual greetings and replies, the orchestrator's sign-off and supervised shutdown. It runs the Mac roster in Linux containers. The trial used the plugin snapshot from revision `11b73b1`.

[Launch the standalone task](task/README.md) using the included runtime and verifier sources.

## Live Roll Call on 2026-12-23

Harbor ran the packaged team at commit `3935545` in 4m 21s. The orchestrator greeted ten workers, read their ten replies and broadcast sign-off. Initialization, communication, quality and shutdown each scored 1.0. The verifier used Claude Haiku for the three quality criteria.

[All 11 seat trajectories](jobs/team-2026-12-23__10-19-51/task__r6Libbr/agent/index.json) · [Hub events](jobs/team-2026-12-23__10-19-51/task__r6Libbr/agent/hub/events.jsonl) · [Judge trajectory](jobs/team-2026-12-23__10-19-51/task__r6Libbr/verifier/trajectory.claude-code.batched-1.ebb3fb903ad342eea2e840ae7d1ac9b1.jsonl) · [Scores and criteria](jobs/team-2026-12-23__10-19-51/task__r6Libbr/verifier/reward-details.json) · [Trial result](jobs/team-2026-12-23__10-19-51/task__r6Libbr/result.json)

This archive contains the recorded trajectories, hub events, collected evidence and scores. Local paths in the job metadata are relative. The raw CLI home directories, databases and launcher logs stay local.

## Original per-seat traces

Each link opens that seat’s ATIF trajectory under `jobs/team/<trial>/agent/<seat>/trajectory.json`.

[orchestrator](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/orchestrator/trajectory.json) · [agent1](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent1/trajectory.json) · [agent2](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent2/trajectory.json) · [agent3](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent3/trajectory.json) · [agent4](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent4/trajectory.json) · [agent5](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent5/trajectory.json) · [agent6](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent6/trajectory.json) · [agent7](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent7/trajectory.json) · [agent8](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent8/trajectory.json) · [agent9](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent9/trajectory.json) · [agent10](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/agent10/trajectory.json)

The [seat index](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/agent/index.json) links each seat to its trajectory relative to `agent/`. Nine came from the original Harbor conversion. Two were recovered from the same trial’s saved sessions using Harbor’s converters. Agent8 ran Grok through the Cursor alias and agent10 ran Pi. Grok preserves the recorded message order without inferred timestamps. The export keeps assistant messages, tool calls and their results, with prompt text, private reasoning, file contents and provider metadata withheld. Container home paths use `$HOME`.

The job and trial reports include the recorded scores, timing and available usage. Trial configs are portable excerpts. The public evidence omits credential-bearing configuration, raw CLI homes, judge transcripts, locks and raw logs. Use the task to run a new trial.

## Local trial on December 16, 2026

| Trial | Initialization | Communication | Shutdown | Quality |
|---|---:|---:|---:|---:|
| Empty control | 0.0 | 0.0 | 0.0 | 0.0 |
| Solo reference | 0.0 | 0.0 | 0.0 | 0.0 |
| Live team | 1.0 | 1.0 | 1.0 | 1.0 |

The lead sent ten individual greetings. Each worker retrieved its greeting, sent its own response and had the response retrieved by the lead. Times are UTC.

| Worker | CLI | Greeting sent | Worker read | Worker replied | Lead read |
|---|---|---|---|---|---|
| agent1 | claude | 12:43:58.841 | 12:44:04.152 | 12:44:06.539 | 12:44:07.310 |
| agent2 | claude | 12:43:59.035 | 12:44:05.037 | 12:44:06.982 | 12:44:07.310 |
| agent3 | claude | 12:43:59.231 | 12:44:04.629 | 12:44:05.614 | 12:44:05.616 |
| agent4 | codex | 12:43:59.418 | 12:44:06.144 | 12:44:09.349 | 12:44:10.602 |
| agent5 | codex | 12:43:59.618 | 12:44:05.406 | 12:44:08.549 | 12:44:09.147 |
| agent6 | codex | 12:43:59.822 | 12:44:06.256 | 12:44:09.291 | 12:44:10.602 |
| agent7 | agy | 12:44:00.038 | 12:44:09.231 | 12:44:12.731 | 12:44:12.734 |
| agent8 | cursor-agent | 12:44:00.234 | 12:44:14.894 | 12:44:16.316 | 12:44:16.318 |
| agent9 | agy | 12:44:00.430 | 12:44:15.052 | 12:44:19.583 | 12:44:19.586 |
| agent10 | pi | 12:44:00.620 | 12:44:08.786 | 12:44:10.068 | 12:44:10.602 |

The orchestrator sent its closing message to all ten at 12:44:21.502, exited with code 0 at 12:44:26.344, and the supervisor confirmed all tracked processes stopped at 12:44:28.461.

> Sign-off from orchestrator: roll call complete — all ten workers (agent1–agent10) replied individually. Thanks everyone; the team is winding down now. No reply needed.
