# Rex team roll call

[Task](task/task.toml) · [Instructions](task/instruction.md) · [Judge criteria](task/tests/rubric/quality/judge.toml) · [Scores](gate.json) · [Messages and inbox receipts](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/exchange.json) · [Startup and shutdown](jobs/team/task_rex-agent-team_zjzk2evx__kQaQZJn/startup.json)

This Harbor eval checks plugin registration across eleven CLIs, ten individual greetings and replies, the orchestrator's sign-off and supervised shutdown. It runs the Mac roster in Linux containers. The trial used the plugin snapshot from revision `11b73b1` and ran `agent9` on `gemini-4-neon-xhigh`. The task now runs `agent9` on `gemini-4-neon-high`, which has no recorded trial yet.

## Run it locally

In this directory, run the following once.

```sh
cp -n .env.example .env
chmod 600 .env
```

Edit [the example settings](.env.example) in your private `.env` copy. Set
`TEAM_HARNESS_GIT_URL` and `HARBOR_GIT_URL` to the HTTPS clone URLs from the maintainer.
Git needs access to Team Harness and the matching Harbor fork. Set `LANE_PROXY` and `LANE_PROXY_KEY` or
point `LANE_PROXY_ENV_FILE` at your existing CLI API settings. The recorded trial used
`REWARDKIT_JUDGE=claude-code` and `REWARDKIT_MODEL=claude-haiku-5-5`.

```sh
./start.sh --setup
./start.sh --check
./start.sh --dry-run
```

Use Python 3.14 or newer for Rex scripts. Setup uses uv to sync the pinned Python environment from [requirements.lock](requirements.lock)
into a local `.eval-venv/` for Harbor only. The [setup instructions](SETUP.md) cover Git access, the
workspace option and how proxy settings reach the team and judge. The proxy check lists available models from the host.
Harbor checks the job separately and may show unresolved agent auth because the hub
handles it.

With Docker running, the `ge-verifier:0.4.7` image available and access to the
[roster's models](task/task.toml), run `./start.sh` for a new live trial. It uses
model credits and writes to `jobs/`. Git ignores your `.env` and new jobs.

## Per-seat traces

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
