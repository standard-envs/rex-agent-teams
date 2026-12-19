#!/usr/bin/env bash
# Keep the original replay command working for saved jobs.
set -euo pipefail
exec bash "$(dirname "$0")/../task/replay_checks.sh" "$@"
