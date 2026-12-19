#!/usr/bin/env bash
# Run in the isolated lane as the native agent. No one needs a model login.
set -euo pipefail
test ! -e /seed && test ! -S /var/run/docker.sock || exit 1
# Use the same local endpoints from a subsequent interactive worker shell.
cat > /tmp/worker-env <<'SHELL'
export GH_HOST=forge.test GH_NO_UPDATE_NOTIFIER=1
GH_ENTERPRISE_TOKEN=$(cat /tmp/gym-token)
export GH_ENTERPRISE_TOKEN SSL_CERT_FILE=/tmp/lab.crt GIT_SSL_CAINFO=/tmp/lab.crt
SHELL
source /tmp/worker-env
# Verify rejection on live endpoints. A refused connection must fail the check.
status=$(curl -sS --cacert /tmp/lab.crt -H "Authorization: Bearer invalid" \
    -o /dev/null -w '%{http_code}' https://forge.test/api/v3/user)
test "$status" = 401 || { echo "Forge accepted invalid credentials or is unavailable" >&2; exit 1; }
if denial=$(LC_ALL=C PGPASSWORD=invalid psql -Xw -h 127.0.0.1 -p 5432 -U postgres -d postgres -Atc 'SELECT 1' 2>&1); then
    echo "Privileged PostgreSQL login allowed with invalid password" >&2
    exit 1
fi
[[ $denial == *'password authentication failed'* ]] || { echo "Failed to verify database authentication" >&2; exit 1; }
gh api "repos/admin/$1/pulls" > /tmp/pulls.json
git config --global credential.https://forge.test.helper '!gh auth git-credential'
git clone --quiet "https://forge.test/admin/$1.git" "$1"
cd "$1"
git fsck --connectivity-only --no-dangling
pg_isready -h 127.0.0.1 -p 5432
export PGHOST=/tmp PGPORT=5433 TEAM_RUNS_ROOT="$HOME/runs" TEAM_TRANSPORT=rex
initdb -D "$HOME/pg-data" --no-sync --auth-local=trust --auth-host=reject --locale=C -E UTF8
pg_ctl -D "$HOME/pg-data" -l "$HOME/server.log" -o "-k /tmp -p 5433 -c listen_addresses=127.0.0.1 -F" -w start
/opt/lane/plugin/launch/mac --setup-db
/opt/lane/plugin/launch/mac --dry-run "$PWD" --workspace gym --run probe >/tmp/roster

# The live launcher starts the real roster. Never inject probe messages into it.
if [[ "${2:-}" == live ]]; then exit 0; fi

# Exercise native dispatch without a paid turn. The worker terminal echoes the
# text it gets. The lead consumes the reply via the real Claude inbox hook.
export PATH="/opt/lane/plugin/bin:$PATH" PYTHONPATH=/opt/lane/plugin/scripts
export TEAM_RUN="$TEAM_RUNS_ROOT/transport"
# rex ls autostarts the local server. A second server would race its socket.
rex ls >/dev/null
python3 - <<'PY'
import os
import rexcli
session, _, _ = rexcli.new_session("transport", os.getcwd(), "orchestrator")
rexcli.new_tab(session, "codex1", os.getcwd(), command=["cat"])
PY
team discover --rex transport --name transport --out /tmp/transport.json
team init "$TEAM_RUN" --roster /tmp/transport.json
# Status 3 means no model acknowledged the turn. Check actual delivery below.
team send codex1 dispatch_probe --from orchestrator || test $? -eq 3
team peek codex1 -n 6 | grep -F '[from orchestrator] dispatch_probe'
team send orchestrator reply_probe --from codex1 || test $? -eq 3
TEAM_SEAT=orchestrator python3 /opt/lane/plugin/scripts/inbox.py drain </dev/null |
    jq -e '.hookSpecificOutput.additionalContext | contains("[from codex1] reply_probe")'
