#!/usr/bin/env bash
# Network-free by default. Optional judge mode reads only the configured judge credentials.
set -euo pipefail
umask 077
case "${REPLAY_JUDGE:-}" in
  ""|diagnostic) ;;
  *) echo 'Unsupported replay judge mode. Use diagnostic or leave unset.' >&2; exit 1 ;;
esac
tests=$(cd "$(dirname "$0")/tests" && pwd)
archive=$(cd "$(dirname "${1:?Expected rex_final.tar.gz and a new output directory}")" && pwd)/$(basename "$1")
test -f "$archive"
mkdir "${2:?Expected new output directory}"
output=$(cd "$2" && pwd)
args=(--network none)
mode=--offline
if [[ ${REPLAY_JUDGE:-} == diagnostic ]]; then
  mode=--diagnostic-judge
  args=(-e REWARDKIT_JUDGE -e REWARDKIT_MODEL -e REWARDKIT_JUDGE_EFFORT -e REWARDKIT_REASONING_EFFORT)
  case "${REWARDKIT_JUDGE:-}" in
    claude-code) args+=(-e CLAUDE_CODE_MODEL_EFFORT -e ANTHROPIC_API_KEY -e ANTHROPIC_BASE_URL -e ANTHROPIC_AUTH_TOKEN -e CLAUDE_CODE_OAUTH_TOKEN) ;;
    codex) args+=(-e CODEX_MODEL_EFFORT -e OPENAI_API_KEY -e OPENAI_BASE_URL -e CODEX_AUTH_JSON -e CODEX_AUTH_JSON_B64) ;;
    agy) args+=(-e AGY_MODEL_EFFORT -e GEMINI_API_KEY -e GOOGLE_GEMINI_BASE_URL) ;;
    *) echo 'Unsupported diagnostic judge route' >&2; exit 1 ;;
  esac
fi
image=${REX_GRADER_IMAGE:-}
if [[ -z $image ]]; then
  image=$(docker build --quiet "$tests")
fi
for name in recomputed retained; do
  value=""
  if [[ $name == recomputed ]]; then value=${REPLAY_CHECKS:-}; else value=${REPLAY_RETAINED:-}; fi
  if [[ -n $value ]]; then
    test -f "$value"
    args+=(-v "$(cd "$(dirname "$value")" && pwd)/$(basename "$value"):/extra/$name.json:ro")
  fi
done
docker run --rm "${args[@]}" -e MODE="$mode" --pull=never -e LITELLM_LOCAL_MODEL_COST_MAP=True \
  -v "$archive:/tmp/rex_final.tar.gz:ro" -v "$tests:/input:ro" -v "$output:/logs/verifier" \
  --entrypoint /bin/bash "$image" -ec '
    mkdir -p /workspace /tests
    cp -R /input/. /tests/
    if [[ -d /extra ]]; then cp /extra/*.json /tests/; fi
    python3 -I /tests/audit.py "$MODE"
  '
