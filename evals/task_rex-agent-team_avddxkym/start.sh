#!/bin/sh
set -eu
umask 077
here=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
python=python3
if [ ! -L "$here/.eval-venv" ] && [ -x "$here/.eval-venv/bin/python" ] && [ "${1:-}" != "--setup" ]; then
    python="$here/.eval-venv/bin/python"
fi
cd "$here"
"$python" -I "$here/task/stage_plugin.py"
exec "$python" -I "$here/run_team.py" ead3b14d252ae6132a970b010c0980961ab78255 "$@"
