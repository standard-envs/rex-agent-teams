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
human_seat() {
    if [[ -n ${AGENT_TEAM_HUMAN:-} ]]; then
        PYTHONPATH="$plugin/scripts" "$plugin/scripts/with-python" -c 'import human; print(human.seat())'
    else
        echo user
    fi
}
main() {
    local cancel=0 request="" plugin=${LANE_PLUGIN:-/opt/lane/plugin} run roster seats seat ready message dsn id team receipts rc canceled still_active d person msg
    local waiting=()
    while (($#)); do
        case $1 in
            --cancel) cancel=1 ;;
            *) [[ -z $request ]] || { echo "wind-down: unexpected argument: $1" >&2; return 2; }; request=$1 ;;
        esac
        shift
    done
    [[ $request =~ ^[A-Za-z0-9._-]+$ ]] || { echo "wind-down: missing or invalid request id" >&2; return 2; }
    # The same lineup.json as say_to_lead uses. A Postgres run has no agents.json.
    run=$(ls -t "${TEAM_RUNS_ROOT:-$HOME/.local/state/rex-agent-team/mac/runs}"/*/lineup.json)
    run=${run%%$'\n'*}
    run=${run%/*}
    dsn=$(jq -er .store "$run/store.json")
    id=$(jq -er .run "$run/store.json")
    team=$(jq -er .team "$run/store.json")
    receipts=$run/locks/shutdown-$request
    mkdir -p "$run/locks"
    # Serialize starts and cancels across the run so a racing start cannot overlap a cancel scan/resume or reactivate a canceled request.
    exec 8>>"$run/locks/shutdown.lock"
    flock 8
    if ((cancel)); then
        rm -rf -- "$receipts"
        psql -Xq -v ON_ERROR_STOP=1 -d "$dsn" -v team="$team" -v run="$id" -v request="$request" <<'SQL'
insert into logbook (team, run_id, seat, event, detail)
select :'team', :'run', 'minder', 'shutdown-canceled', :'request'
where not exists (
    select 1 from logbook
    where run_id = :'run' and event = 'shutdown-canceled' and detail = :'request'
);
SQL
        for msg in "$run/when-idle"/*/*.json; do
            [[ -f $msg ]] || continue
            if jq -e --arg req "shutdown-ready $request" \
                '.from == "minder" and ((.text // "") | endswith($req))' "$msg" >/dev/null 2>&1; then
                rm -f -- "$msg"
            fi
        done
        still_active=0
        for d in "$run/locks"/shutdown-*/; do
            [[ -d $d ]] && still_active=1
        done
        if ((still_active)); then
            exec 8>&-
            return 0
        fi
        if [[ -f $run/ended ]]; then
            person=$(human_seat)
            TEAM_SEAT="$person" "$plugin/bin/board" --run "$run" left --resume || { rc=$?; exec 8>&-; return "$rc"; }
        fi
        exec 8>&-
        rc=0
        "$plugin/bin/team" --run "$run" send orchestrator "Manual shutdown canceled; resume work." --from minder --when-idle || rc=$?
        case $rc in
            0|3|4) return 0 ;;
            *) return "$rc" ;;
        esac
    fi
    canceled=$(psql -XqAt -v ON_ERROR_STOP=1 -d "$dsn" -v run="$id" -v request="$request" <<'SQL'
select 1 from logbook
where run_id = :'run' and event = 'shutdown-canceled' and detail = :'request'
limit 1;
SQL
    )
    if [[ -n $canceled ]]; then
        exec 8>&-
        return 1
    fi
    roster=$("$plugin/bin/team" --run "$run" roster --json)
    seats=$(jq -er '.[].tab' <<<"$roster")
    mkdir -p "$receipts"
    psql -Xq -v ON_ERROR_STOP=1 -d "$dsn" -v team="$team" -v run="$id" -v request="$request" <<'SQL'
insert into logbook (team, run_id, seat, event, detail)
select :'team', :'run', 'minder', 'shutdown-requested', :'request'
where not exists (
    select 1 from logbook
    where run_id = :'run' and event in ('shutdown-requested', 'shutdown-canceled') and detail = :'request'
);
SQL
    printf -v message 'Manual shutdown requested. Stop taking or assigning work. Finish the current safe step. Commit and push only if already authorized and all checks and reviews allow it. Verify any push. Preserve blocked or unfinished work. For each unfinished ticket you hold, write board handoff with branch, commit, local edits, tests, blockers and next step, then run board drop or board block so no ticket stays taken. Do not run lane-done. When safe to stop, run: %q log "$TEAM_SEAT" shutdown-ready %s' "$plugin/bin/team" "$request"
    # A failed lead or a busy seat must not delay delivery to the others.
    while IFS= read -r seat; do
        send_request "$seat" </dev/null 8>&- &
    done <<<"$seats"
    wait
    exec 8>&-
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
    [[ -d $receipts ]] || return 1
    echo "Every seat acknowledged shutdown."
    # Close under the board lock. A lost SSH reply may leave it already closed.
    if [[ -f $run/ended ]]; then
        "$plugin/bin/board" --run "$run" left && [[ -f $run/ended ]] || return 10
    else
        person=$(human_seat)
        TEAM_SEAT="$person" "$plugin/bin/board" --run "$run" left --end || return 10
    fi
}
main "$@" </dev/null
