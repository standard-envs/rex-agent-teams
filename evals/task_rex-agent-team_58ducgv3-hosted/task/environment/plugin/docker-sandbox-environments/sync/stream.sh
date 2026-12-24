# Runs in a lane, on the bash that ./lane follow keeps open there: prints the record's changes as they happen, for as
# long as the Mac reads them. Each change is one block of lane.sql's lines, ending in its "end" line; a block the Mac
# already has is not printed again. ./lane puts `have` (the Mac's last :have) and `sql` (lane.sql) before this.
# The lane's Postgres is read here, every 2 seconds, so the only traffic to the Mac is what changed. An empty line
# every 30 seconds tells the Mac the stream is alive, and ends this within 30 seconds of the Mac going away.
set -uo pipefail
# A database that hangs ends this, so the Mac connects again and its clocks keep running: 10 seconds to connect, and 30
# for each copy (limit, which tests put before this).
db="postgresql:///rex_agent_team?port=5433&connect_timeout=10"
export PGOPTIONS="-c statement_timeout=${limit:-30s}"
last= quiet=0
while :; do
    # psql reads the query from a string: this script's own stdin is the script.
    out=$(psql -XqAt -v ON_ERROR_STOP=1 -d "$db" <<<"\\set have '$have'"$'\n'"$sql") || exit 1
    [[ ${out##*$'\n'} == end$'\t'* ]] || exit 1  # no end line: a cut-short copy, which the Mac would not count
    rows=
    [[ $out != *$'\n'* ]] || rows=${out%$'\n'*}
    # Only a digest of the last block is kept between copies, never the record's rows.
    sum=$(sort <<<"$rows" | sha256sum)  # sorted: lane.sql gives its rows in no set order
    if [[ -n $rows && $sum != "$last" ]]; then
        printf '%s\n' "$out" || exit 0
        last=$sum quiet=0
    elif ((++quiet >= 15)); then
        echo || exit 0
        quiet=0
    fi
    end=${out##*$'\n'} end=${end#end$'\t'}
    have=${end%%$'\t'*}
    sleep 2
done
