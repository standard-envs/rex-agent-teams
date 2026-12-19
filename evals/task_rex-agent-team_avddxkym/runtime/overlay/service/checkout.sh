#!/usr/bin/env bash
# Populate an empty, network-isolated lane from its already validated private capture.
set -euo pipefail
lane=${1:?lane container}
inputs=${GYM_INPUTS:?}
state=$inputs/initial-state.json
base=$(jq -er '.base_sha' "$state")
boundary=$(jq -er '.shallow' "$state")
[[ $base =~ ^[0-9a-f]{40}$ && $boundary =~ ^[0-9a-f]{40}$ ]]
[[ $(jq -er '.base_ref' "$state") == main && $(cat "$inputs/shallow") == "$boundary" ]]
inside() { docker exec -i -u agent -w /workspace "$lane" "$@"; }
# An unexpected working tree is an installation error. Never wipe or reuse it.
inside bash -ec 'test -z "$(ls -A .)"; git init -q -b main .'
inside git index-pack --stdin < "$inputs/history.pack"
inside bash -ec 'printf "%s\n" "$1" >.git/shallow; git checkout -q -B main "$2"; git update-ref refs/remotes/origin/main "$2"' -- "$boundary" "$base"
jq -er '.open_pulls[] | [.head,.sha] | @tsv' "$state" | while IFS=$'\t' read -r branch head; do
    [[ $head =~ ^[0-9a-f]{40}$ && $branch != main ]]
    inside git check-ref-format "refs/remotes/origin/$branch" </dev/null
    inside git update-ref "refs/remotes/origin/$branch" "$head" "" </dev/null
done
inside git fsck --connectivity-only --no-dangling
[[ $(inside git rev-parse HEAD) == "$base" ]]
inside git for-each-ref --format='%(refname) %(objectname)' refs/heads refs/remotes
