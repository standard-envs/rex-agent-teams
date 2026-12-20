#!/bin/bash
# Fresh lane image, isolated HOME, and only the trusted opening's command table.
set -euo pipefail
# The action uses minutes for each review task. OCR_LLM_TIMEOUT is in seconds.
review_args=(--format json --timeout "$REVIEW_TASK_TIMEOUT")
[[ "$STREAM_PROGRESS" == true ]] || review_args+=(--audience agent)
if [[ -n "${OCR_REVIEW_CONCURRENCY:-}" ]]; then review_args+=(--concurrency "$OCR_REVIEW_CONCURRENCY"); fi
if [[ -n "${OCR_BACKGROUND:-}" ]]; then review_args+=(--background "$OCR_BACKGROUND"); fi
if [[ -n "${OCR_REVIEW_EFFORT:-}" ]]; then review_args+=(--effort "$OCR_REVIEW_EFFORT"); fi
if [[ "${MAX_TOKENS_BUDGET:-0}" != 0 ]]; then review_args+=(--max-tokens-budget "$MAX_TOKENS_BUDGET"); fi
if [[ "$1" == --check-options ]]; then
    OCR_NO_UPDATE=1 ocr review "${review_args[@]}" --help
    exit 0
fi
base=$1 head=$2
export HOME=/home/agent/reviewer CODEX_HOME=/home/agent/reviewer/.codex OCR_NO_UPDATE=1
export PATH=/tmp/tools:/home/agent/.local/bin:/usr/bin:/bin
mkdir -p "$CODEX_HOME" "$HOME/repo"
cd "$HOME"
cat > "$CODEX_HOME/config.toml" <<EOF
model_provider = "gym"
[model_providers.gym]
name = "gym"
base_url = "http://$RELAY:8111/v1"
wire_api = "responses"
env_key = "GYM_LOCAL_TOKEN"
request_max_retries = 0
stream_max_retries = 0
EOF
export GYM_LOCAL_TOKEN=local-only
codex --version >&2
ocr --version >&2
printf '{"harness":"codex","effort":"%s"}' "$EFFORT" > card.json
OCR_AGENT_CLI_COMMAND=$(python3 /tmp/tools/agent_cli.py card.json)
# OCR supplies the diff. The model needs no terminal or write access to this
# isolated worker. Keep the CLI read-only even when nested namespaces are unavailable.
test -f /.dockerenv && test "$(id -u)" != 0
grep -q '^NoNewPrivs:[[:space:]]*1$' /proc/self/status
if grep -Eq '^[^[:space:]]+[[:space:]]+00000000[[:space:]]' /proc/net/route; then exit 1; fi
[[ "$OCR_AGENT_CLI_COMMAND" == *"-s workspace-write"* ]] || exit 1
OCR_AGENT_CLI_COMMAND=${OCR_AGENT_CLI_COMMAND/-s workspace-write/-s read-only --disable shell_tool}
OCR_AGENT_CLI_COMMAND="python3 -I /tmp/tools/session.py $OCR_AGENT_CLI_COMMAND"
export OCR_AGENT_CLI_COMMAND OCR_LLM_PROTOCOL=agent-cli
ocr config set llm.protocol agent-cli >&2
ocr config set llm.model "$OCR_LLM_MODEL" >&2
ocr config set language "$OCR_LANGUAGE" >&2
cd repo
git init -q -b main
git index-pack --stdin >/dev/null
echo "$base" > .git/shallow
git update-ref refs/heads/main "$base"
git checkout -q --detach "$head"
test "$(git merge-base main HEAD)" = "$base"
[[ ! -e .ocr-agent && ! -L .ocr-agent ]]
ocr review --from "$base" --to "$head" "${review_args[@]}" >/tmp/result.json
bash /tmp/tools/report-unreviewed.sh /tmp/result.json >&2
cat /tmp/result.json
