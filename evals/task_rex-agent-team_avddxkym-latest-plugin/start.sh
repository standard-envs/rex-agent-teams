#!/bin/sh
set -eu
umask 077
here=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
python=python3
if [ ! -L "$here/.eval-venv" ] && [ -x "$here/.eval-venv/bin/python" ] && [ "${1:-}" != "--setup" ]; then
    python="$here/.eval-venv/bin/python"
fi
exec "$python" -I "$here/run_team.py" 1a1804858180757474c9812d817e6b263d3fd909 "$@"
