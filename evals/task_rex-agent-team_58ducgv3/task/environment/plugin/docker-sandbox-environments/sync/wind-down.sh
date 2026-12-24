# Sent over SSH by ./lane rm, including to lanes built before this script existed.
set -euo pipefail
# A refresh can overlap a disconnected SSH session. Hold the seat's lock
# through delivery and record the outcome before writing to the SSH channel.
send_request() {
    local seat=$1 receipt output rc=0
    trap '' HUP
    receipt=$receipts/seat-$(jq -nr --arg seat "$seat" '$seat | @uri')
    exec 9>>"$receipt"
    flock 9
    [[ ! -s $receipt ]] || return 0
    output=$("$plugin/bin/team" --run "$run" send "$seat" "$message" --from minder --when-idle 2>&1) || rc=$?
    case $rc in
        1|2|126|127) echo "Could not deliver to $seat. Will retry." >&2 ;;
        *) echo "$rc" >&9 ;;  # includes 3 (unseen) and 4 (unlogged): never repeat an uncertain send
    esac
    echo "$output"
}
main() {
    local request=$1 plugin=${LANE_PLUGIN:-/opt/lane/plugin} run roster seats seat ready message dsn id receipts
    local waiting=()
    # The same lineup.json as say_to_lead uses. A Postgres run has no agents.json.
    run=$(ls -t "${TEAM_RUNS_ROOT:-$HOME/.local/state/rex-agent-team/mac/runs}"/*/lineup.json)
    run=${run%%$'\n'*}
    run=${run%/*}
    roster=$("$plugin/bin/team" --run "$run" roster --json)
    seats=$(jq -er '.[].tab' <<<"$roster")
    dsn=$(jq -er .store "$run/store.json")
    id=$(jq -er .run "$run/store.json")
    receipts=$run/locks/shutdown-$request
    mkdir -p "$receipts"
    printf -v message 'Manual shutdown requested. Stop taking or assigning work. Finish the current safe step. Commit and push only if already authorized and all checks and reviews allow it. Verify any push. Preserve blocked or unfinished work. Park each ticket you hold and use board handoff with branch, commit, local edits, tests, blockers and next step. Do not run lane-done. When safe to stop, run: %q log "$TEAM_SEAT" shutdown-ready %s' "$plugin/bin/team" "$request"
    # A failed lead or a busy seat must not delay delivery to the others.
    while IFS= read -r seat; do
        send_request "$seat" </dev/null &
    done <<<"$seats"
    wait
    ready=$(psql -XqAt -v ON_ERROR_STOP=1 -d "$dsn" -v run="$id" -v request="$request" <<'SQL'
select distinct seat from logbook
where run_id = :'run' and event = 'shutdown-ready' and detail = :'request';
SQL
    )
    while IFS= read -r seat; do
        grep -Fxq -- "$seat" <<<"$ready" || waiting+=("$seat")
    done <<<"$seats"
    if ((${#waiting[@]})); then
        echo "Waiting for: ${waiting[*]}"
        "$plugin/bin/board" --run "$run" left || true
        return 10
    fi
    echo "Every seat acknowledged shutdown."
    # Close under the board lock. A lost SSH reply may leave it already closed.
    if [[ -f $run/ended ]]; then
        "$plugin/bin/board" --run "$run" left && [[ -f $run/ended ]] || return 10
    else
        local person=user
        if [[ -n ${AGENT_TEAM_HUMAN:-} ]]; then
            person=$(PYTHONPATH="$plugin/scripts" "$plugin/scripts/with-python" -c 'import human; print(human.seat())')
        fi
        TEAM_SEAT="$person" "$plugin/bin/board" --run "$run" left --end || return 10
    fi
}
main "$@" </dev/null
