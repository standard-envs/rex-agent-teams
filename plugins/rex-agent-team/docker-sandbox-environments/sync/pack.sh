# Runs in a lane, on the bash that ./lane starts there: stops the team, then prints what is worth keeping as a .tgz.
# In it: every CLI's session logs, the team's run folders, and lane-saved/, which holds
#   files.sha256   the checksum of every other file, for the Mac to check its copy against
#   session        the orchestrator's session id
#   workflow_id    the live workflow id, when this lane was connected to one, and run: its run's name there
#   outcomes.json  the current run's masked board report, when the board could be read and was not empty
#   counts         how many rows each table of the record has
#   unpushed/      work that is not on the main branch on GitHub: commits as a git bundle, changes as a patch, new files
#   panes/         every Rex pane's screen and scrollback as HTML, before the team is stopped
#   commits/       start.json and end.json: where the repo stood when the lane started and ended (lane-commits)
#   not-saved      each checkout whose unpushed work could not be saved, which keeps the lane
#   same-name/     files whose name a Mac cannot tell from another's
# The traces come whatever else fails: nothing after the seats have stopped may end this script before its tar.
# No login files. Keep the retryable pane captures in shared memory and the archive staging area in /tmp.
set -euo pipefail
main() {
exec 3>&1 >&2
cd ~
keep=/dev/shm/lane-saved
mkdir -p "$keep"
# Two saves at once would each delete what the other has gathered.
exec 9>/dev/shm/lane-pack.lock
flock -n 9 || { echo "this lane is already being saved"; exit 1; }

seat_of() { { tr '\0' '\n' < "/proc/$1/environ"; } 2>/dev/null | sed -n 's/^TEAM_SEAT=//p' | head -1; }
for p in $(pgrep -x claude || true); do
    [[ $(seat_of "$p") == orchestrator && -f ~/.claude/sessions/$p.json ]] || continue
    id=$(jq -r 'select(.kind == "interactive").sessionId' ~/.claude/sessions/"$p".json)
    # An orchestrator that was never prompted has no log.
    [[ -z $id ]] || ! compgen -G "$HOME/.claude/projects/*/$id.jsonl" >/dev/null || echo "$id" > "$keep/session"
done

# Each pane's screen and scrollback as its seat left it, named by its window (the seat), while the seats still run.
# A save that is tried again keeps what an earlier try captured: by then the seats may be stopped, or Rex gone.
panes() {
    local s sessions names list b w f failed=0
    mkdir -p "$keep/panes"
    sessions=$(rex --autostart=false ls -q --short=false) || return 1  # Rex gone or failing: its panes are not saved
    for s in $sessions; do
        names=$(rex window ls -s "$s" --json | jq -c '[.windows[] | select(.window_id != null) | {(.window_id): .label}] | add // {}') &&
            list=$(rex block ls -s "$s" --json | jq -r --argjson n "$names" '.blocks[] | [.block_id, ((.window_id | strings | $n[.]) // "pane")] | @tsv') ||
            { failed=1; continue; }
        while IFS=$'\t' read -r b w; do
            [[ -n $b ]] || continue
            f=$keep/panes/${w//[^A-Za-z0-9_-]/_}-${b##*-}.html
            [[ ! -e $f ]] || continue  # saved by an earlier try, before the seats stopped
            if rex capture -b "$b" --format html > "$f.part" && mv "$f.part" "$f"; then :; else rm -f "$f.part"; failed=1; fi
        done <<<"$list"
    done
    return "$failed"
}
panes || echo "some panes could not be captured; the logs still are"

# A log that is still growing would not match its checksum.
[[ ! -x ~/.local/bin/lane-usage ]] || ~/.local/bin/lane-usage --stop  # a lane from an older image has none
# Every seat's process, and each parent above it that hides its own: Codex's launcher makes itself unreadable, so
# only its child shows TEAM_SEAT, and a launcher left running starts that child again, which goes on writing its log.
seats() {
    local p q
    for p in /proc/[0-9]*; do
        p=${p#/proc/}
        [[ -n $(seat_of "$p") ]] || continue
        echo "$p"
        q=$(ps -o ppid= -p "$p" | tr -d ' ')
        while [[ -n $q && $q != 1 && ! -r /proc/$q/environ ]]; do
            echo "$q"
            q=$(ps -o ppid= -p "$q" | tr -d ' ')
        done
    done
}
stop=()  # kept across both rounds: once its child is gone, a launcher no longer shows it is a seat's
for signal in TERM KILL; do
    stop+=($(seats))
    for p in "${stop[@]}"; do kill -s "$signal" "$p" 2>/dev/null || true; done
    sleep 5
done
# LANE_RTK: once no seat can run another command, the last of what rtk saved each seat, and each seat's record, in
# the state folder copied below.
[[ ! -d ~/.local/share/rtk/seats ]] || ~/.local/bin/lane-rtk final || echo "rtk's records could not be kept; the run still is"

export GIT_OPTIONAL_LOCKS=0  # a git status would write to the disk
# Every answer from git is assigned before it is tested: inside [[ ]] its failure would read as "nothing to save".
# On 2026-12-17 one Git bundle alone was 261 MiB. /dev/shm had only 64 MiB.
# Keep the original panes and session for retries, but release the large files after each attempt.
stage=$(mktemp -d /tmp/lane-save.XXXXXXXX)
trap 'rm -r -- "$stage"' EXIT
mkdir "$stage/lane-saved"
# The newest run folder's name, which each seat's launch line gave se as SE_WORKFLOW_RUN. ./lane and lane-start pass
# no TEAM_RUNS_ROOT into a lane, and a run folder outside $HOME/.local/state/rex-agent-team would not be saved below either.
run=$(ls -t "${TEAM_RUNS_ROOT:-$HOME/.local/state/rex-agent-team/mac/runs}"/*/lineup.json 2>/dev/null) || run=
run=${run%%$'\n'*} run=${run%/lineup.json}
run=${run##*/}
workflow=$(. ~/.lane-env >/dev/null 2>&1; printf %s "${SE_WORKFLOW_ID-}") || workflow=
if [[ -n $workflow ]]; then
    { printf '%s\n' "$workflow" > "$stage/lane-saved/workflow_id" && printf '%s\n' "$run" > "$stage/lane-saved/run"; } ||
        echo "the workflow's id and run could not be kept"
fi
for item in panes session; do
    [[ ! -e $keep/$item ]] || cp -R "$keep/$item" "$stage/lane-saved/"
done
keep=$stage/lane-saved
save_repo() (  # <checkout> <destination> [logical checkout]: one bundle and a pass over its worktrees
    set -e
    repo=$1 out=$2
    physical=$(cd -- "$repo" && pwd -P)
    logical=${3:-${repo%/}}
    # A linked checkout may turn up again as an untracked directory inside another tree.
    key=$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir | sha256sum)
    [[ ! -e $stage/seen-${key%% *} ]] || return 0
    touch "$stage/seen-${key%% *}"
    mkdir -p "$out"
    # A bundle takes only the newest stash unless each has a name, which a full disk cannot give it.
    git -C "$repo" stash list --format=%H | while read -r c; do
        git -C "$repo" update-ref "refs/stashes/$c" "$c" || git -C "$repo" stash show -p --binary --include-untracked "$c" > "$out/stash-$c.patch"
    done
    # What is not on the main branch, which your clone will have. Any other branch may be gone from GitHub, and a bundle
    # that builds on one cannot be opened.
    main=$(git -C "$repo" rev-parse -q --verify refs/remotes/origin/HEAD || true)
    ours=(--exclude='refs/remotes/*' --all ${main:+--not "$main"})
    new=$(git -C "$repo" rev-list -n 1 "${ours[@]}")
    [[ -z $new ]] || git -C "$repo" bundle create -q "$out/commits.bundle" "${ours[@]}"
    git -C "$repo" worktree list --porcelain -z | while IFS= read -r -d '' field; do
        [[ $field == "worktree "* ]] || continue
        tree=${field#worktree }
        [[ -d $tree ]] || continue
        logical_tree=$tree
        if [[ $tree == "$physical" || $tree == "$physical/"* ]]; then
            logical_tree=$logical${tree#"$physical"}
        fi
        # Work inside a submodule is not saved, so a lane that has any is kept (not-saved).
        new=$(git -C "$tree" submodule foreach -q --recursive 'git status --porcelain && git rev-list -n 1 --all --not --remotes')
        [[ -z $new ]] || { echo "a submodule of $tree has work that is not on GitHub"; exit 1; }
        new=$(git -C "$tree" status --porcelain)
        [[ -n $new ]] || continue
        name=$out/${logical_tree#"$HOME/"}
        mkdir -p "$(dirname "$name")"
        base=$(git -C "$tree" rev-parse -q --verify HEAD || git hash-object -t tree /dev/null)  # or it has no commits yet
        git -C "$tree" diff --binary "$base" > "$name.patch"
        # Git emits a nested checkout as one directory. Never let tar walk it, which
        # would include its .git and ignored files. Save independent repositories separately.
        git -C "$tree" ls-files -oz --exclude-standard | while IFS= read -r -d '' file; do
            if [[ $file == */ ]]; then
                save_repo "$tree/${file%/}" "$out/nested/${logical_tree#"$HOME/"}/${file%/}" "$logical_tree/${file%/}" </dev/null >&2
            else
                printf '%s\0' "$file"
            fi
        done | tar -C "$tree" --no-recursion --null -T - -cf "$name.new-files.tar"
    done
)
for repo in ~/workspace/*/; do
    [[ -d $repo/.git ]] || continue
    set +e  # not `save_repo || ...`, which would turn off its own set -e
    save_repo "$repo" "$keep/unpushed/$(basename "$repo")"
    st=$?
    set -e
    repo=${repo%/}
    ((st == 0)) || echo "${repo#"$HOME/"}" >> "$keep/not-saved"
done

# Where the repo started and ended (lane-commits), for run.json: an end lane-done did not take is read now.
mkdir -p "$keep/commits"
[[ ! -f ~/.lane-commits/start.json ]] || cp ~/.lane-commits/start.json "$keep/commits/"
if [[ -f ~/.lane-commits/end.json ]]; then
    cp ~/.lane-commits/end.json "$keep/commits/"
elif [[ -x ~/.local/bin/lane-commits && -f ~/.lane-commits/start.json ]]; then  # a lane from an older image has none
    ~/.local/bin/lane-commits read > "$keep/commits/end.json" || rm -f "$keep/commits/end.json"
fi

# A lane that was stopped may come back without its Postgres.
pg_isready -q -p 5433 || /opt/lane/plugin/server/setup-db 9>&- || echo "the lane's Postgres did not start"
run_dir=${TEAM_RUNS_ROOT:-$HOME/.local/state/rex-agent-team/mac/runs}/$run
helper=(/opt/lane/plugin/scripts/with-python /opt/lane/plugin/scripts/workflow_outcomes.py)
# The Mac supplies this script, so the image may have a helper that ignores flags.
if [[ -n $workflow && -n $run && -d $run_dir ]] &&
    capability=$(env -u TEAM_RUN timeout 30 "${helper[@]}" --capabilities 2>/dev/null) &&
    [[ $capability == masked-omit-empty-v1 ]]; then
    if TEAM_RUN="$run_dir" timeout 30 "${helper[@]}" --omit-empty > "$keep/outcomes.json"; then
        [[ -s $keep/outcomes.json ]] || rm -f "$keep/outcomes.json"
    else
        rm -f "$keep/outcomes.json"
        echo "the board outcomes could not be read"
    fi
fi
store=$(jq -r '.store // empty' .lane.json 2>/dev/null) || store=
store=${store:-postgresql:///rex_agent_team?port=5433}
# A lane that writes to the Mac's own database (LANES_DATABASE_URL) has nothing of its record to bring.
[[ $store != postgresql:///* ]] || psql -XqAt -v ON_ERROR_STOP=1 -d "$store" > "$keep/counts" <<'SQL' || rm -f "$keep/counts"
select 'events', count(*) from events union all select 'ledger', count(*) from ledger
union all select 'messages', count(*) from messages union all select 'logbook', count(*) from logbook
union all select 'comments', count(*) from comments;
SQL
has_session_log() {
    local id=$1 p f
    [[ $id =~ ^[0-9a-f-]{36}$ ]] || return 1
    for p in \
        ".claude/projects/*/$id.jsonl" \
        ".gemini/antigravity-cli/brain/$id/.system_generated/logs/transcript.jsonl" \
        ".gemini/antigravity-cli/conversations/$id.pb" \
        ".codex/sessions/*/*/*/*$id*.jsonl" \
        ".pi/agent/sessions/*/*$id*.jsonl" \
        ".grok/sessions/*/$id/*" \
        ".grok/agent-host/sessions/$id/*"; do
        while IFS= read -r f; do
            [[ -f $f ]] && return 0
        done < <(compgen -G "$p" 2>/dev/null || true)
    done
    return 1
}
if [[ ! -s $keep/session ]]; then
    id=$(psql -XqAt -v ON_ERROR_STOP=1 -v run="$run" -v team="$(jq -r .lineup .lane.json 2>/dev/null)" -d "$store" 2>/dev/null <<'SQL'
select session_id from sessions
where seat = 'orchestrator' and ((:'run' = '' and team = :'team') or run_id = :'run')
order by started desc limit 1;
SQL
    ) || id=
    ! has_session_log "$id" || echo "$id" > "$keep/session"
fi
if [[ -n ${SE_NAME-} && $store == postgresql:///* ]]; then
    pg_dump -d "$store" > "$keep/board.sql" || {
        rm -f "$keep/board.sql"
        echo "the board database could not be dumped" >> "$keep/not-saved"
    }
fi
# A ./lane that was following this lane before an update knows nothing of not-saved, and keeps a lane with no counts.
[[ ! -e $keep/not-saved ]] || rm -f "$keep/counts"

# Paths under the home folder and the staging directory, which the Mac unpacks into one folder.
home=() && for d in .claude/projects .codex/sessions .pi/agent/sessions .grok/sessions .grok/agent-host/projects \
    .grok/agent-host/sessions .gemini/antigravity-cli/{conversations,brain,implicit} .local/state/rex-agent-team; do
    [[ ! -d $d ]] || home+=("$d")
done
: "${home[0]:?nothing to save}"
# A Mac takes plans/audit.md and plans/AUDIT.md for one name, and keeps only the later (2026-12-22). Every such file after
# the first goes in lane-saved/same-name/<n>/, under its own path.
declare -A seen=()
twins=0
apart() {  # <folder>: of the names under it that come in, print those that can go as they are; lane-twins has the others
    local f to
    while IFS= read -r -d '' f; do
        if [[ -z ${seen[${f,,}]-} ]]; then
            seen[${f,,}]=1
            printf '%s\0' "$f"
        else
            to=lane-saved/same-name/$((++twins))/$f
            mkdir -p "$stage/${to%/*}" && cp "$1/$f" "$stage/$to" || rm -f "$stage/$to"
            printf '%s\0' "$to" >> "$stage/lane-twins"
        fi
    done
}
# The Mac deletes the lane once it has what files.sha256 lists, so the list has every file that was found, read or not.
# One that cannot be read gets zeros, which no copy has: the Mac names it, and judges it as any other that did not come.
sums() {  # <list>: a line for every file on it
    local f
    xargs -0r sha256sum < "$1" > "$stage/sums" ||
        while IFS= read -r -d '' f; do
            sha256sum "$f" 2>/dev/null || printf '%064d  %s\n' 0 "$f"
        done < "$1" > "$stage/sums"
    cat "$stage/sums"
}
unlisted=
find "${home[@]}" -type f ! -name antigravity-oauth-token ! -name auth.json ! -name .credentials.json -print0 > "$stage/all" ||
    unlisted="a folder that could not be listed"  # find names it, in the save's log
: > "$stage/lane-twins"
apart ~ < "$stage/all" > "$stage/lane-home"
cd "$stage"
find lane-saved -type f ! -name files.sha256 ! -path 'lane-saved/same-name/*' -print0 > all
apart "$stage" < all > lane-shm
cat lane-twins >> lane-shm
(cd ~ && sums "$stage/lane-home") > lane-saved/files.sha256
sums lane-shm >> lane-saved/files.sha256
[[ -z $unlisted ]] || printf '%064d  %s\n' 0 "$unlisted" >> lane-saved/files.sha256
printf 'lane-saved/files.sha256\0' >> lane-shm
# The Mac checks the archive and checksums; a service save must report an incomplete archive itself.
tar_status=0
tar -cz --null -C ~ -T "$stage/lane-home" -C "$stage" -T "$stage/lane-shm" >&3 || tar_status=$?
if [[ -n ${SE_NAME-} ]]; then
    ((tar_status == 0)) || return "$tar_status"
    [[ -z $unlisted && ! -s $keep/not-saved ]] || return 1
else
    ((tar_status <= 2))
fi
}
main </dev/null
