## Test the opening without a model

Follow the [task-only rehearsal](task/REHEARSAL.md) with the populated opening archive. Inside its task directory run `python3.14 build.py --cold`, then `python3.14 rehearse.py --pair`. This builds the worker sandbox and one shared services container from source. The two-trial check probes Git, Linear MCP, the native board, messaging, Postgres, Temporal and organization creation through the migrated application API.

To work inside the sandbox with focused CI, use `python3.14 -I -u rehearse.py --ci-logs ../ci-logs` after building and open the worker shell printed at startup. See the [CI rehearsal instructions](task/REHEARSAL.md#work-on-a-pr-with-ci-running).

Add `--review-model deepseek-flash` to opt into paid Open Code Review through the proxy. See the [review instructions](task/REHEARSAL.md#add-open-code-review-to-the-same-push) for credentials and evidence. The paid team launch below still uses its existing service installation. The review-enabled watcher supports [isolated release, migration and API QA](task/REHEARSAL.md#rehearse-a-local-release). Successful local rollouts save a private Git bundle and database dump under the release report directory. Full upstream CI and grading remain separate.

Use the [two-way transport check](task/REHEARSAL.md#check-a-two-way-delivery-after-teardown) to replay a native exchange after teardown. Read `evidence.txt` beside the verifier results for each seat’s verified sends, receives and unscored inputs. The exchange denominator uses the full roster saved at launch. A missing wait window leaves delivery unmeasured.

## Shared services required

See [the runtime installation and preflight](runtime/README.md) for this task's operator repairs and [the trial log](TRIAL-LOG.md) for the evidence behind them.

For the paid team launcher, restore the matching replay package under `task/environment` and run `./start.sh --setup` from a trusted checkout. The launcher uses the cache built from this task’s manifest. A standalone source rehearsal does not populate that cache. Run `./start.sh --dry-run` after setup to check the launch.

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

## Swap a model for one local configuration

To run the Codex seat and Open Code Review on DeepSeek Flash, add this line to the task’s private `.env`.

```dotenv
TEAM_MODEL_REPLACEMENTS='{"gpt-6.3-astra":"deepseek-flash"}'
```

Each exact ID swap applies once across matching seats and Open Code Review. The launcher keeps each CLI, reasoning setting, credential route and the separate judge. Both endpoints must support the replacement. Remove the line to use the recorded models. For the standalone rehearsal, pass `--review-model` explicitly.

`./start.sh --check` prints the requested swaps and checks proxy access. The live launcher checks for unmatched IDs before agents start and writes the selected IDs to `jobs/<job>/<trial>/native/model-routes.json`. Confirm actual usage in `agent/hub/model_calls.json` and the review logs.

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


## Inspect and replay a trial

Open `jobs/<job>/<trial>/agent/<seat>/trajectory.json` after the agent phase. The verifier reads one private `rex_final.tar.gz` archive, including supporting traces and service records. Its original per-item verdicts are in `verifier/reward-details.json`. See [offline replay and job export](runtime/README.md#offline-replay-and-job-export). Keep the archive, job ZIP and raw logs private.
