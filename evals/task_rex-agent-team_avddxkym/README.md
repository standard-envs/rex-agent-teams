# Running the User and Organization Model eval

[Use the standalone task](task/README.md) for setup, preflight and live runs. The outer launcher forwards all arguments. Unless overridden with `REX_RUN_DIR`, the run directory is this folder. Keep the local `.env` and raw trial logs private.

## Swap a model for one local configuration

To run the Codex seat and Open Code Review on DeepSeek Flash, add this line to the run directory’s private `.env`.

```dotenv
TEAM_MODEL_REPLACEMENTS='{"gpt-6.3-astra":"deepseek-flash"}'
```

Each exact ID swap applies once across matching seats and Open Code Review. The launcher keeps each CLI, reasoning setting, credential route and the separate judge. Both endpoints must support the replacement. Remove the line to use the recorded models. For the standalone rehearsal, pass `--review-model` explicitly.

`./start.sh --check` prints the requested swaps and checks proxy access. The live launcher checks for unmatched IDs before agents start and writes the selected IDs to `jobs/<job>/<trial>/native/model-routes.json`. Confirm actual usage in `agent/hub/model_calls.json` and the review logs.

## Choose who pays for model calls

Open Code Review requires the shared HTTPS proxy even if every seat has a direct route. Set `LANE_PROXY` and `LANE_PROXY_KEY` together or configure `LANE_PROXY_ENV_FILE`. Review runs on the operator. A direct seat credential stays with its assigned route.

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

The launcher uses uv to synchronize the bundled wheels and locked dependencies under the run directory. See [wheels.json](task/wheels.json) for source revisions and hashes.

Setup creates a missing `.env` and preserves existing settings.

The check lists seat overrides and calls `GET /v1/models` on a configured shared
proxy without generating tokens. It checks host access only. It does not validate
individual keys, token expiry, model IDs or Docker connectivity. Harbor's dry
run checks task and import wiring. The team hub handles model login, so Harbor can
report unresolved agent authentication. Neither check starts agents or tests the judge.

Run `./start.sh` for a live trial. It can incur model charges. Additional Harbor flags
pass through. New jobs go under `jobs/`. Each recorded seat trajectory lives at
`jobs/<job>/<trial>/agent/<seat>/trajectory.json`.


## Enter the actual trial

During a live run, inspect the hub, shared lane and application services with the commands below. On teardown, the launcher stops the containers and keeps their files for inspection.

During a paid launch, Harbor controls the setup deadline. Each change in which clients are still starting appears as `native_clients_pending` in the sandbox ledger. A `native_cli_routes` entry means the whole lineup passed a single readiness check. A model request can still fail afterward.

Use the exact job and trial directory printed by the launcher. These commands use the sandbox ledger written when that lane was created.

```sh
trial="jobs/<job>/<trial>"   # substitute the actual directory
lane=$(jq -r 'select(.event=="created" and .member=="lane") | .sandbox' "$trial/sandbox-ledger.jsonl")
docker exec -it -u agent -w /workspace "$lane" bash
# From the host, inspect the services sharing that lane's network
docker exec -it "${lane}-forge" sh
```

After shutdown the ledger's `retained` entry lists the instance IDs. Use `docker ps -a` to locate the stopped verifier for that trial. Inspect the retained world before editing it. Changes to a container affect that instance only. Save fixes in the task source for future launches. The grader uses the archive collected at the end of the trial.

For a merged pull request the verifier compares the opening and final forge snapshots with the recorded head, base, landing, CI and Open Code Review job. When the event stream lacks a thread or check summary, it can recover partial readiness credit for resolved threads and completed checks through the earlier of the snapshot time and merge time. The original packets stay in `/tmp/rex-evidence/packets`. A recovered condition cannot establish message delivery, a board decision or permission to merge.

## Watch a running trial

In a second terminal, open the task directory. Pick the trial you started, especially if several are running.

```sh
ls -dt jobs/*/task__*/live
# Follow the newest trial
live=$(ls -dt jobs/*/task__*/live | head -1)
tail -n 40 -f "$live/combined.log"
```

Files are private to each trial. Use `orchestrator.log` or a seat's log for a single conversation. The reader follows native transcripts, so a seat appears when it writes a session record and visible content. It also follows Rex board activity and the hub, lane and services containers. Use `environment.log` for just those events. Docker logs include container output, while the terminal still shows build and launcher output.

The combined file shows events in arrival order. Timestamps use UTC. A delayed transcript can appear after newer messages. These logs can contain private tool data. Keep them local. The verifier uses the exported evidence and the final trajectories remain separate.

## Test the opening without a model

Follow the [task-only rehearsal](task/REHEARSAL.md) after setup. Inside its task directory run `python3.14 build.py --cold`, then `python3.14 rehearse.py --pair`. This builds the worker sandbox and one shared services container from source. The two-trial check probes Git, Linear MCP, the native board, messaging, Postgres, Temporal and organization creation through the migrated application API.

To work inside the sandbox with focused CI, use `python3.14 -I -u rehearse.py --ci-logs ../ci-logs` after building and open the worker shell printed at startup. See the [CI rehearsal instructions](task/REHEARSAL.md#work-on-a-pr-with-ci-running).

Add `--review-model deepseek-flash` to opt into paid Open Code Review through the proxy. See the [review instructions](task/REHEARSAL.md#add-open-code-review-to-the-same-push) for credentials and evidence. The paid team launch uses the same lane and services build recipes. The review-enabled watcher supports [isolated release, migration and API QA](task/REHEARSAL.md#rehearse-a-local-release). Successful local rollouts save a private Git bundle and database dump under the release report directory. Full upstream CI and grading remain separate.

Use the [two-way transport check](task/REHEARSAL.md#check-a-two-way-delivery-after-teardown) to replay a native exchange after teardown. Read `evidence.txt` beside the verifier results for each seat’s verified sends, receives and recipient inputs. The report lists missing, unavailable and failed probes separately for each scored revision. A missing required observation can withhold the score. The evidence inventory also lists probes for conditional work that never reached a published revision. Read the scoring decision in `grading-report.md`.

When Grok Build omits a typed input’s time from the converted trajectory, the collector looks for the exact user turn in that seat’s active session database. It uses a unique matching timestamp and leaves ambiguous inputs untimed. This can corroborate a round trip. Only an independent delivery observation can establish a verified receipt. Replaying an older archive without that database will preserve its original coverage. The exchange denominator uses the full roster saved at launch. [Replay the private trial archive](task/REHEARSAL.md#replay-a-private-trial) to inspect trace-backed round trips separately from authenticated deliveries.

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

## Check the grader

`check_grader.py` tests the grader itself on finished runs, with no container and no model, in under a minute. Put each run's `rex_final.tar.gz` in one folder as `<name>.tar.gz`.

```sh
python3 check_grader.py ~/rex-runs
```

It stops with a problem when a score moved from `grader_scores.json`, when no saved run fully passes a check, when a team that never started scores, or when a fault put into the best run is missed or lowers an unrelated check. It also stops when a run where everything went right scores under 91, or when a run holds proof that a check did not find. That second kind is listed under *Grader faults* in every trial's `grading-report.md` too: it never changes the score, and it means the zero beside it is the grader's. After a change you meant to make, run it again with `--accept`. Add each new run to the folder, above all runs by other models.

## Inspect and replay a trial


Open `jobs/<job>/<trial>/agent/<seat>/trajectory.json` after the agent phase. The verifier reads one private `rex_final.tar.gz` archive, including supporting traces and service records. Open `verifier/grading-report.md` for each line item and its evidence. A check with no proof in the trial fails and is listed under *Checks with no proof*, so one missing proof never holds back the score. `verifier/reward-details.json` holds every check's score with its reason. A gap in the recording itself still ends in a grading error with no score, such as a damaged archive, a missing seat trajectory or a forge observer that stopped early. See [offline replay](task/README.md). Keep the archive, job ZIP and raw logs private.
