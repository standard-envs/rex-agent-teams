set -eu
# lane-done would otherwise call the base image's board instead of the frozen one.
export LANE_PLUGIN=/opt/plugin
test -x "$LANE_PLUGIN/bin/board"
test -x "$LANE_PLUGIN/docker-sandbox-environments/bin/lane-done"
export AGENT_TEAM_MAC_LINEUP=/tmp/trial-lineup.json
cd /workspace
export GH_HOST=forge.test GH_ENTERPRISE_TOKEN="$(cat /tmp/gym-token)" GH_NO_UPDATE_NOTIFIER=1
export SSL_CERT_FILE=/tmp/lab.crt GIT_SSL_CAINFO=/tmp/lab.crt
if ! test -f "$HOME/.lane.json";then
 jq '.roster="/tmp/trial-roster.json"' /tmp/trial-lineup.json >"$HOME/.lane.json"
fi
export PGHOST=/tmp PGPORT=5433 TEAM_RUNS_ROOT="$HOME/runs" TEAM_TRANSPORT=rex
# The interactive shell in each Rex pane also needs the native tools and local forge.
cat >>"$HOME/.bashrc" <<'ENV'
export LANE_PLUGIN=/opt/plugin
export PATH="/opt/plugin/docker-sandbox-environments/bin:/opt/plugin/bin:/usr/lib/postgresql/18/bin:$PATH"
export GH_HOST=forge.test GH_ENTERPRISE_TOKEN="$(cat /tmp/gym-token)" GH_NO_UPDATE_NOTIFIER=1
export SSL_CERT_FILE=/tmp/lab.crt GIT_SSL_CAINFO=/tmp/lab.crt PGHOST=/tmp PGPORT=5433
ENV
rex ls >/dev/null
/opt/plugin/launch/mac /home/agent/workspace/general-environments --workspace gym --run probe >"$HOME/launch.log" 2>&1 || { tail -5 "$HOME/launch.log";exit 1; }
# lane-start takes this reading in a real lane; the lead's closing report compares against it.
lane-commits start "$(readlink -f /workspace)" >/dev/null || true
psql rex_agent_team -Atc 'select count(*) from seats'
export TEAM_RUN="$HOME/runs/probe"
ls -1 "$TEAM_RUN" >/dev/null
