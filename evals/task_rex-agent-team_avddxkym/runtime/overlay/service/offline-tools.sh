#!/usr/bin/env bash
# Align the offline builder cache and per-worktree hook lookup with a native Rex lane.
set -euo pipefail
cd /workspace
config="$HOME/.config/uv/uv.toml"
mkdir -p "$(dirname "$config")"
if [[ ! -e "$config" ]]; then
    (set -C; printf 'offline = true\n' > "$config")
else
    grep -Eq '^offline *= *true$' "$config" || { echo 'Inspect existing uv settings before provisioning' >&2; exit 1; }
fi
case "$(git config --get core.hooksPath || true)" in
    ""|/workspace/.githooks) git config core.hooksPath .githooks ;;
    .githooks) ;;
    *) echo 'Unknown hook installation' >&2; exit 1 ;;
esac
test -x "$(git rev-parse --git-path hooks/pre-push)"
