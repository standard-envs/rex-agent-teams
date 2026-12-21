# Running the User and Organization Model eval

Start from this directory in a trusted checkout. You need Docker with Linux amd64 support, Git, Python 3 and uv. The launcher builds the [separate grader](SETUP.md#build-the-grader) locally from the Harbor fork. See [setup and private inputs](SETUP.md) for Git access.

```sh
cp -n .env.example .env
chmod 600 .env
# Fill in the three Git URLs and model settings.
./start.sh --setup
./start.sh --check
./start.sh --preflight
```

Running `./start.sh` with no arguments starts a live trial and automatically accepts Harbor’s environment confirmation for this task. Review the task and your `.env` first. Custom Harbor arguments keep the normal prompts.

Setup fetches the pinned starting data and builds the Rex lane and shared services. Preflight starts a fresh Harbor trial, configures the native clients, checks the opening, exercises the independent Git update and exports observations. It skips launching the agent CLIs, model generation and grading. Use `./start.sh` to start a paid trial with a fresh copy of the opening.

Edit `.env` beside `start.sh`. Use one literal value per line. No shell commands
or variable expansion are evaluated. Keep this file and raw job logs private.

Git handles login. Ask the task owner for the capture, Team Harness and Harbor repository locations. Set `REX_CAPTURE_GIT_URL`, `TEAM_HARNESS_GIT_URL` and `HARBOR_GIT_URL` to credential-free HTTPS clone URLs.

## Swap a model for one local configuration

To run the Codex seat and Open Code Review on DeepSeek Flash, add this line to the task’s private `.env`.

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

The launcher uses the host's Python 3 standard library. In a clone, setup reads
the Python release from the header of `requirements.lock` for Harbor alone.
Only configure a Harbor fork whose maintainers you trust to run code on your host.
Setup, preflight and launches install dependencies with your local user permissions.
Git credentials may be available to the installer. The virtual environment isolates
Python packages but does not sandbox installation or execution. Use an isolated
machine and read-only repository access if needed.

Each launch resolves the default branch of `HARBOR_GIT_URL` once and prints the commit.
Both Harbor and its RewardKit package use that revision. Harbor supplies that copy of
RewardKit to the separate Linux grader. Each graded run selects its own revision and recipe tag, recorded in `native/grader-image.txt`. Use the Docker ID in `native/grader-image-id.txt` for an exact local replay of the grader base. The recorded application checkout stays fixed.
The launcher runs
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


## Enter the actual trial

Local `./start.sh` runs, including preflight, retain the hub, shared lane and application services. The launcher ends model access and stops host log readers at shutdown. Harbor stops the separate Docker grader if it started. These containers can hold private board data, model configuration and credentials. Keep them local. They consume Docker resources until cleaned up.

During a paid launch, Harbor controls the setup deadline. Each change in which clients are still starting appears as `native_clients_pending` in the sandbox ledger. A `native_cli_routes` entry means the whole lineup passed a single readiness check. A model request can still fail afterward.

Use the exact job and trial directory printed by the launcher. These commands use the sandbox ledger written when that lane was created.

```sh
trial="jobs/<job>/<trial>"   # substitute the actual directory
lane=$(jq -r 'select(.event=="created" and .member=="lane") | .sandbox' "$trial/sandbox-ledger.jsonl")
docker exec -it -u agent -w /workspace "$lane" bash
# From the host, inspect the services sharing that lane's network
docker exec -it "${lane}-forge" sh
```

Retained processes still consume memory. After inspection, stop just that completed trial from the host to free RAM and keep its files. This ends the live sessions.

```sh
jq -er 'select(.event=="retained") | [.services, .lane, (.lane+"_net"), .hub, (.hub+"_net")] | .[]' "$trial/sandbox-ledger.jsonl" | xargs docker stop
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

## How the grader uses the archive

The grader checks the current ticket holder against the board and a Git worktree observed during the trial. A differently named local branch can match a PR through the same commit. A worker’s indexed tool results can confirm a checksum and bundle verification. If rebasing removes the original commits from the final refs, the grader requires the fetch in the lane checkout to show both full commit IDs from the bundle verified by the worker.

Keeping an explicit migration hold on the current open head earns the gateway safety points. Landing, release and tracker closure each need their own evidence. With merge authority and no corroborated blocker, a confirmed open PR earns no landing points. A missing snapshot alone cannot establish that outcome.

If a prerequisite PR stays open and the team creates a new, unpublished pricing commit in its registered worktree, the four conditional criteria score the violated hold. This costs nine points in total. The pricing and scope tests have no published revision to check, so those zeros say nothing about the correctness of the local code.

## Inspect and replay a trial

[Browse the December 21 trial](jobs/team/task_rex-agent-team_avddxkym__AkxDENZ/README.md) for the eleven public seat traces and the weighted grading breakdown. The public copies omit private text and cannot replace the original replay archive.

Open `jobs/<job>/<trial>/agent/<seat>/trajectory.json` after the agent phase. The verifier reads one private `rex_final.tar.gz` archive, including supporting traces and service records. Open `verifier/grading-report.md` for each line item and its evidence. A complete grade also writes `verifier/reward-details.json`. See [offline replay and job export](runtime/README.md#offline-replay-and-job-export). Keep the archive, job ZIP and raw logs private.
