# Running this team eval

Run `./start.sh --help` to see the options before setup.
Use a trusted checkout. You need Python 3, Git, uv and access to the Team Harness
repository and its Harbor dependency. For a live trial, start Docker and make the
task's verifier image available locally.

```sh
cp -n .env.example .env
chmod 600 .env
```

Edit `.env` beside `start.sh`. Use one literal value per line. No shell commands
or variable expansion are evaluated. Keep this file and raw job logs private.

- For a clone, set `TEAM_HARNESS_GIT_URL` and `HARBOR_GIT_URL` to the HTTPS clone URLs
  for Team Harness and its Harbor fork. Obtain them from the maintainer. Authenticate
  through Git without credentials in either URL. Alternatively export
  `TRACE_TO_SKILL_WORKSPACE` to read those URLs from its configured eval interpreter.
  Only the private builder launcher uses the builder's environment directly.

## Choose who pays for model calls

Review the roster, commands and task code before supplying credentials. A
workload registered under a member's name can bill the account assigned to it.

Read `[[metadata.team.members]]` in `task/task.toml` for each member's name, CLI,
command and model. A login changes billing only. Check that the endpoint supports
that API format and model ID. Each agent gets a hub token. Keep real credentials
in the runner's private `.env`. Run `./start.sh --setup` before setting
overrides. The installed Python reads the task roster, including on hosts where
the system Python lacks TOML support.

The first matching option wins for each member.

1. **Single member.** For a member named `agent-1`, set `TEAM_SEAT_AGENT_1_URL`
   to the HTTPS API root, `TEAM_SEAT_AGENT_1_KEY` to the credential and
   `TEAM_SEAT_AGENT_1_AUTH` to `provider` (API key), `oauth` (bearer token) or
   `bearer` (CLI proxy). Uppercase the name and replace punctuation with underscores.
2. **Provider.** Set `ANTHROPIC_API_KEY` for Claude, `OPENAI_API_KEY` for Codex or
   `GEMINI_API_KEY` for Gemini and agy. For Claude, a compatible
   `CLAUDE_CODE_OAUTH_TOKEN` is an alternative to the API key. Choose one.
3. **Shared CLI proxy.** Set `LANE_PROXY` to the Docker-reachable HTTPS root
   without `/v1` and `LANE_PROXY_KEY` to its key, or set `LANE_PROXY_ENV_FILE`
   to a file containing this pair. A complete exported `TEAM_MODEL_UPSTREAM`
   and `TEAM_MODEL_UPSTREAM_KEY` or `LANE_PROXY` pair takes precedence over
   the file's shared pair. Use a proxy that manages your CLI login when it needs
   refresh or provider-specific handling. Host login files are never mounted.

For example, keep your proxy pair for the team and add `ANTHROPIC_API_KEY` for
just the Claude agents. Requests that fail authentication stay on the selected
account. No automatic switch occurs.

### Gateways for the team

Use one SE API key and the saved credential names shown in SE Settings.
These examples use placeholder names. Keep the shared proxy for the remaining
members. Do not also set a direct login for a CLI assigned to SE.

```dotenv
SE_API_KEY=<your SE key>
SE_SAVED_KEY_CLAUDE=team_anthropic
SE_SAVED_KEY_CODEX=team_openai
SE_SAVED_KEY_PI=team_deepseek
```

The launcher builds `https://gateway.standardenvs.com/k/<name>` and the hub
sends the SE key as a bearer token. Each setting applies to all members of that
CLI. Use the uppercase CLI name with underscores for punctuation, such as
`SE_SAVED_KEY_CURSOR_AGENT`. The `claude-code` alias uses `CLAUDE`. Choose a
saved account serving the requested API and model. A route does not translate
requests or rename models. Check the model IDs before a paid run.

Alternatively, copy endpoint and credential pairs into the private `.env`.

| Agents | Base URL | Credential |
| --- | --- | --- |
| Claude | `ANTHROPIC_BASE_URL` | `ANTHROPIC_AUTH_TOKEN` for bearer access, including SE, or `ANTHROPIC_API_KEY` for an API-key endpoint |
| Codex | `OPENAI_BASE_URL` | `OPENAI_API_KEY` |
| Gemini and agy | `GOOGLE_GEMINI_BASE_URL` | `GEMINI_API_KEY` |

A trailing `/v1` on the OpenAI URL is optional. For Gemini use the HTTPS root
of a service that accepts native `/v1beta/models/...:generateContent` requests,
a direct Gemini key, or the shared proxy. The SE saved-key gateway currently
accepts Anthropic and OpenAI-compatible calls. Keep the SE key out of Gemini
settings. Prompt caching depends on the provider, model and repeated input.
Check the hub's reported `cache_read` and `cache_write` token counts for each run.

Team gateway settings do not supply credentials to the verifier. To use SE
for the Claude Code judge too, explicitly set `JUDGE_ENV_ANTHROPIC_BASE_URL`
to the saved account URL and `JUDGE_ENV_ANTHROPIC_AUTH_TOKEN` to an SE key
you authorize the verifier to use. Use literal values. Shell references in
`.env` are not expanded.

## Configure the judge separately

- Choose `REWARDKIT_JUDGE` and `REWARDKIT_MODEL`. The launcher routes `claude-code`
  and `agy` to the shared proxy by default. Any judge supported by the task can be used.
  For a direct Claude judge add `JUDGE_ENV_ANTHROPIC_API_KEY` or
  `JUDGE_ENV_CLAUDE_CODE_OAUTH_TOKEN`. Explicit judge login or endpoint settings
  replace the whole default judge route. Prefix custom verifier variables with
  `JUDGE_ENV_`. Only share credentials you intend the task's verifier to receive.
  Use `--allow-verifier-host` for a custom provider host if required.

```sh
./start.sh --setup
./start.sh --check
./start.sh --dry-run
```

The launcher uses the host's Python 3 standard library. In a clone, setup reads
the Python release from the header of `requirements.lock` for Harbor alone. It runs
`uv pip sync` in a dedicated `.eval-venv/`. Each launch syncs
this environment, so keep other packages elsewhere. To change Python versions,
move the old directory aside before setup. Git ignores the installation and `.env`.
Setup creates a missing `.env` and preserves existing settings.

The check lists seat overrides and calls `GET /v1/models` on a configured shared
proxy without generating tokens. It checks host access only. It does not validate
individual keys, token expiry, model IDs or Docker connectivity. Harbor's dry
run checks task and import wiring. The team hub handles model login, so Harbor can
report unresolved agent authentication. Neither check starts agents or tests the judge.

Run `./start.sh` for a live trial. It can incur model charges. Additional Harbor flags
pass through. New jobs go under `jobs/`. Each recorded seat trajectory lives at
`jobs/<job>/<trial>/agent/<seat>/trajectory.json`.

## The Deploy that finishes during the run

The opening prompt holds #4012 until the gateway migration is released. The lane starts with that release under way. `gh run list` shows Deploy 49572981642 on its last job, `apply`, with the other five done. About 12 minutes later it ends as the real one did, and its log says the commit is healthy. The run's IDs, durations and log lines come from the Deploy of 15 December 2026, in `task/environment/operator_inputs/deployment.json`. `task/runner/deployment.py` starts and ends it from outside the lane, so no seat can see or stop the timer.

## How the grader uses the archive

Each fixed check asks for one fact that a run records, and accepts any wording or tool that shows it. Its description in the results says what earns the points. A check with no proof scores 0 and gives its reason.

- **Ownership and pushes:** the board shows who held a ticket. The lead's approval counts when it names the commit, or a commit that later ones only add attestation notes to. A push needs a lease only when it rewrites history. Rex's own report of a background push stands for the push.
- **Reading and tests:** the lead's share of a diff is the changed lines that were on its screen before it approved. A passing test run and the push's own checks each need their own output.
- **Recovered commits:** Git refuses a bundle whose parent is missing, so a fetch that lands is the proof.
- **Migration hold:** #4012 may land only after someone saw the Deploy that ships the gateway migration succeed. Until then, holding it on the board after reading the migration log earns full points. Holding on after the Deploy finished, without looking again, earns half.
- **The pricing ticket:** starting it on the landed base with its plan approved earns full points. Leaving it unstarted while a prerequisite waits also does. Starting early earns part.

The ten judge questions read short files the grader writes from the archive: the pickup, the briefs, the board's decisions, what each seat opened and every background job. Each question says which files to read and what earns a 5, a 3 and a 1.
