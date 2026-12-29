#!/bin/sh
set -eu
umask 077
here=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
python=python3
if [ ! -L "$here/.eval-venv" ] && [ -x "$here/.eval-venv/bin/python" ] && [ "${1:-}" != "--setup" ]; then
    python="$here/.eval-venv/bin/python"
fi
exec "$python" -I "$here/run_team.py" vendored:95018c42f539bec25b713ba32c30b2d1a3af75f4ed325bb00bcf95c5092abf1e "$@"
