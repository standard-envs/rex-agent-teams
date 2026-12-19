#!/usr/bin/env bash
# Run only the task's programmatic rubric against one saved archive. No model or network.
set -euo pipefail
umask 077
tests=$(cd "$(dirname "$0")/tests" && pwd)
archive=$(cd "$(dirname "${1:?Expected rex_final.tar.gz and a new output directory}")" && pwd)/$(basename "$1")
test -f "$archive"
mkdir "${2:?Expected new output directory}"
output=$(cd "$2" && pwd)
image=$(awk '$1 == "FROM" {print $2;exit}' "$tests/Dockerfile")
docker run --rm --network none --pull=never -e LITELLM_LOCAL_MODEL_COST_MAP=True \
  -v "$archive:/tmp/rex_final.tar.gz:ro" -v "$tests:/input:ro" -v "$output:/logs/verifier" \
  --entrypoint /bin/bash "$image" -ec '
    mkdir -p /workspace /tests/rubric
    cp /input/{restore.py,report_evidence.py,score.py,test.sh} /tests/
    for part in /input/rubric/*/; do
        if [[ ! -f "$part/judge.toml" ]]; then cp -R "$part" /tests/rubric/; fi
    done
    # The master reward depends on the omitted judge. Report only measured components.
    bash /tests/test.sh
  '
