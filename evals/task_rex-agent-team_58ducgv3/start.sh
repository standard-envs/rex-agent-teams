#!/bin/sh
# Build this eval from its own files and run the whole team in it, as the platform does. Settings come from .env here.
set -eu
umask 077
here=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
exec uv run --no-project --python 3.13 \
    --with "team-harness[hub] @ git+https://github.com/standard-envs/team-harness@fb1284304783a6fe32dd4f60ff5d93ecefe4870c" \
    python "$here/run_team.py" "$@"
