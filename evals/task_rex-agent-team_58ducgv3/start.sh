#!/bin/sh
# Build this eval from its own files and run the whole team in it, as the platform does. Settings come from .env here.
set -eu
umask 077
here=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
exec uv run --no-project --python 3.13 \
    --with "team-harness[hub] @ git+https://github.com/standard-envs/team-harness@c8522f39c9d61112726720a191c8df5027cf2b99" \
    python "$here/run_team.py" "$@"
