#!/usr/bin/env bash
# Read both Git and local filesystem state in a live pair of worker containers.
set -euo pipefail
cd "$1"
export GH_HOST=forge.test SSL_CERT_FILE=/tmp/lab.crt GIT_SSL_CAINFO=/tmp/lab.crt
GH_ENTERPRISE_TOKEN=$(cat /tmp/gym-token)
export GH_ENTERPRISE_TOKEN
if [[ $3 = write ]]; then
    touch "$2"
    git push -q origin "HEAD:refs/heads/$2"
else
    head=$(git ls-remote origin "refs/heads/$2")
    if [[ $3 = present ]]; then
        test -f "$2" && test -n "$head"
    else
        test ! -e "$2" && test -z "$head"
    fi
fi
