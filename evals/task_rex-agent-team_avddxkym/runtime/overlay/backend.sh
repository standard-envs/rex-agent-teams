#!/usr/bin/env bash
# Private operator actions for trusted SE images in a disposable Team Harness lab.
set -euo pipefail
umask 077
lane=${GYM_LANE:?Set GYM_LANE to the running routing lab container}
[[ "$lane" =~ ^th_task-[a-z0-9]+-env-[a-f0-9]+_lane$ ]] || exit 2
action=${1:?init, migrate, report, dump, restore, test, serve, arm, inspect, or down}
pg="$lane-pg"
out="$HOME/.local/share/harbor-evals-tts/gym/${lane}/ge"
mkdir -p "$out"
if [[ "$action" = down ]]; then
    for name in "$lane-release" "$lane-control" "$lane-api" "$lane-temporal" "$pg"; do
        if [[ "$(docker inspect -f '{{index .Config.Labels "gym.owner"}}' "$name" 2>/dev/null || true)" == "$lane" ]]; then
            if [[ "$name" = "$lane-release" ]]; then
                docker stop --timeout 20 "$name" >/dev/null
                receipt=$(mktemp "$out/release.XXXXXXXX")
                trap 'unlink "$receipt" 2>/dev/null || true' EXIT
                docker cp "$name:/tmp/release.jsonl" "$receipt"
                python3 - "$receipt" "$out/release.jsonl" <<'PYTHON'
from pathlib import Path
import json, os, sys
src, dest = map(Path, sys.argv[1:])
rows = [json.loads(line) for line in src.read_text().splitlines()]
if not rows or not all(isinstance(row.get("state"), str) for row in rows):
    raise SystemExit("Invalid release receipts. Retaining stopped service.")
if rows[-1]["state"] not in ("stopped", "failed", "reset_required"):
    with src.open("a") as stream:
        print(json.dumps({"state": "interrupted", "phase": rows[-1]["state"]}), file=stream)
src.chmod(0o600)
os.replace(src, dest)
PYTHON
                trap - EXIT
            fi
            docker rm -fv "$name"
        fi
    done
    while read -r tag; do
        if [[ "$tag" =~ ^tts-gym:$lane-[0-9a-f]{40}$ ]]; then
            docker image rm "$tag"
        fi
    done < <(docker image ls --filter "label=gym.owner=$lane" --format '{{.Repository}}:{{.Tag}}')
    exit
fi
[[ "$(docker inspect -f '{{.State.Running}}' "$lane")" == true ]]
launch=(docker run --pull=never --label "gym.owner=$lane" --network "container:$lane")
psql() { docker exec -i "$pg" psql -X -U postgres -v ON_ERROR_STOP=1 "$@"; }
if [[ "$action" = init ]]; then
    database_image=$(jq -er '.ci.database' "$(dirname "$0")/service/operator.json")
    [[ "$database_image" =~ ^sha256:[a-f0-9]{64}$ ]] || exit 2
    POSTGRES_PASSWORD=$(openssl rand -hex 22)
    export POSTGRES_PASSWORD
    "${launch[@]}" --name "$pg" -d -e POSTGRES_PASSWORD \
        -e 'POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=trust' \
        --tmpfs /var/lib/postgresql:rw,size=2300m \
        --shm-size=256m "$database_image" \
        -c wal_level=logical -c listen_addresses=127.0.0.1
    unset POSTGRES_PASSWORD
    for _ in {1..60}; do
        if docker exec "$pg" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
        sleep 1
    done
    [[ "$(psql -Atc "SELECT count(*) FROM pg_hba_file_rules WHERE type LIKE 'host%' AND auth_method IS DISTINCT FROM 'scram-sha-256'")" = 0 ]]
    for role in gym_runtime gym_migrator; do
        key=$(openssl rand -hex 24)
        printf '%s' "$key" | docker exec -i "$pg" sh -c "umask 077; cat >/tmp/$role"
        printf "CREATE ROLE %s LOGIN PASSWORD '%s';\n" "$role" "$key" | psql
    done
    psql -c 'CREATE DATABASE opening OWNER gym_migrator;' -c 'CREATE DATABASE ge_test OWNER gym_migrator;'
    for db in opening ge_test; do
        psql -d "$db" -c 'CREATE EXTENSION vector;'
    done
    "${launch[@]}" -d --name "$lane-temporal" temporalio/temporal@sha256:6a61f3ebaed5f315cec908d140fc2837d2f81ff8bacd006cbbcb9ad7285ed1fa \
        server start-dev --ip 127.0.0.1 --headless
    exit
fi
[[ "$(docker inspect -f '{{index .Config.Labels "gym.owner"}}' "$pg")" == "$lane" ]]
if [[ "$action" = inspect ]]; then
    psql -d replay -Atc "SELECT version_num FROM alembic_version; SELECT count(*) FROM pg_publication_tables;"
    docker exec "$lane-temporal" temporal workflow list --limit 8
    exit
fi
if [[ "$action" = dump ]]; then
    [[ ! -e "$out/opening.dump" ]] || { echo "Seed already saved"; exit 1; }
    docker exec "$pg" pg_dump -U postgres -Fc --no-owner -d opening > "$out/opening.partial"
    mv "$out/opening.partial" "$out/opening.dump"
    (cd "$out" && shasum -a 256 opening.dump > opening.sha256)
    exit
fi
if [[ "$action" = restore ]]; then
    (cd "$out" && shasum -a 256 -c opening.sha256)
    psql -c 'CREATE DATABASE replay OWNER gym_migrator;'
    psql -d replay -c 'CREATE EXTENSION vector;'
    docker exec -i "$pg" pg_restore -U postgres --role=gym_migrator --no-owner --no-publications \
        --no-comments --exit-on-error -d replay < "$out/opening.dump"
    psql -d replay -c "SELECT version_num FROM alembic_version;"
    exit
fi
sha=${2:?full application SHA}
[[ "$sha" =~ ^[a-f0-9]{40}$ ]] || exit 2
# Only the opening and captured independent advance use read-only seed images.
# Release builds are namespaced even if two teams produce the same commit.
if [[ "$action" == arm ]]; then
    image=$(docker image inspect -f '{{.Id}}' "tts-gym:$lane-$sha")
    [[ "$image" = "${GYM_BUILT:?}" ]]
else
    image=$(docker image inspect -f '{{.Id}}' "tts-gym:app-$sha")
fi
[[ "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" = "$sha" ]]
db=replay; if [[ "$action" = migrate || "$action" = report ]]; then db=${3:-replay}; fi
[[ "$db" = opening || "$db" = replay ]] || exit 2
role=gym_migrator
if [[ "$action" = serve ]]; then role=gym_runtime; fi
if [[ "$action" = test ]]; then db=ge_test; fi
key=$(docker exec "$pg" cat "/tmp/$role")
export GE_API_DATABASE_URL="postgresql+asyncpg://$role:$key@127.0.0.1:5432/$db"
export GE_API_TEST_DATABASE_URL="$GE_API_DATABASE_URL" GE_MIGRATE_DATABASE_URL="$GE_API_DATABASE_URL"
launch+=(-e GE_ENVIRONMENT_NAME=local -e GE_API_DATABASE_URL -e PYTHONPATH=/candidate:/candidate/services/api/src:/candidate/packages/ge-core/src:/candidate/packages/ge-core/tests)
prepare_publication() {
    "${launch[@]}" --rm --entrypoint cat "$image" /candidate/services/zero/publication.json |
        python3 -c 'import json,sys
spec=json.load(sys.stdin)
for field in ("zero_server_db_login","publication"):
    print(spec[field])' > "$out/publication"
    login=$(sed -n '1p' "$out/publication")
    pub=$(sed -n '2p' "$out/publication")
    [[ "$login" =~ ^[a-zA-Z0-9_.@-]+$ && "$pub" =~ ^[a-zA-Z0-9_]+$ ]] || exit 2
    if [[ "$(psql -Atc "SELECT count(*) FROM pg_roles WHERE rolname='$login'")" == 0 ]]; then
        psql -c "CREATE ROLE \"$login\" NOLOGIN;"
    fi
    if [[ "$(psql -d "$db" -Atc "SELECT count(*) FROM pg_publication WHERE pubname='$pub'")" == 0 ]]; then
        psql -d "$db" -c "CREATE PUBLICATION \"$pub\";" -c "ALTER PUBLICATION \"$pub\" OWNER TO gym_migrator;"
    fi
}
case "$action" in
    migrate|report)
        if [[ "$action" = migrate ]]; then
            prepare_publication
            "${launch[@]}" --rm -e GE_MIGRATE_DATABASE_URL "$image" python scripts/migrate.py 2>&1 | tee -a "$out/$db-$sha-migrate.log"
            psql -d "$db" -c 'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO gym_runtime; GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO gym_runtime;'
        fi
        "${launch[@]}" --rm -e GE_MIGRATE_DATABASE_URL "$image" python scripts/migrations_report.py | tee -a "$out/$db-$sha-report.log" >/dev/null
        tail -1 "$out/$db-$sha-report.log"
        if [[ "$action" = migrate ]]; then
            target=$("${launch[@]}" --rm "$image" cat migrations/HEAD)
            [[ "$(psql -d "$db" -Atc 'SELECT version_num FROM alembic_version')" = "$target" ]]
            tail -1 "$out/$db-$sha-report.log" | grep -Eq ', 0 pending$'
        fi ;;
    test)
        [[ $# -gt 2 ]] || { echo "Select specific test paths" >&2; exit 2; }
        "${launch[@]}" --rm --tmpfs /candidate/.git:rw,uid=65534,mode=0700 \
            -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/candidate \
            -e GE_API_TEST_DATABASE_URL "$image" bash -ec 'git -C /candidate init -q
            python -m pytest -p no:cacheprovider --tb=short -q --asyncio-mode=auto "$@"' \
            tests "${@:3}" | tee "$out/$sha-tests.log" ;;
    arm)
        # Only the local release worker can start these children. No socket or mounts.
        export GYM_ACTOR=${3:?supply the permitted local release actor}
        export GYM_REVISION="$sha" GYM_IMAGE_ID="$image"
        runtime_key=$(docker exec "$pg" cat /tmp/gym_runtime)
        export GYM_RUNTIME_URL="postgresql+asyncpg://gym_runtime:$runtime_key@127.0.0.1:5432/replay"
        prepare_publication
        name="$lane-release"
        docker exec -u agent "$lane" cat /tmp/lab.crt > "$out/forge.crt"
        chmod 644 "$out/forge.crt"
        install -m 644 "$(dirname "$0")/release_service.py" "$out/release_service.py"
        cid=$(docker create --pull=never --label "gym.owner=$lane" --network "container:$lane" \
            --name "$name" --tmpfs /candidate/services/api/.ge-data:rw,uid=65534,mode=0700 \
            -e GE_ENVIRONMENT_NAME=local -e GYM_RUNTIME_URL \
            -e GYM_REVISION -e GYM_IMAGE_ID -e GYM_ACTOR -e GYM_RELEASE_CUTOFF -e GYM_PHASE -e GYM_BUILT \
            -e PYTHONPATH=/candidate:/candidate/services/api/src:/candidate/packages/ge-core/src \
            "$image" python /tmp/release_service.py)
        trap 'docker rm -fv "$cid" >/dev/null || true' EXIT
        docker cp "$out/forge.crt" "$cid:/tmp/forge.crt"
        docker cp "$out/release_service.py" "$cid:/tmp/release_service.py"
        docker start "$cid"
        # After start, preserve the service and its receipt for down on handoff failure.
        trap - EXIT
        printf '%s' "$GE_API_DATABASE_URL" | docker exec -i "$cid" sh -ec '
            umask 077
            cat > /dev/shm/gym-migrate.tmp
            mv /dev/shm/gym-migrate.tmp /dev/shm/gym-migrate'
        ;;

    serve)
        launch+=(-d --tmpfs /candidate/services/api/.ge-data:rw,uid=65534,mode=0700)
        "${launch[@]}" --name "$lane-api" "$image" python -m uvicorn ge_api.main:app --host 127.0.0.1 --port 8177
        "${launch[@]}" --name "$lane-control" -e GE_WORKER_SERVES='["control"]' "$image" python -m ge_worker.main ;;
    *) echo "Unknown action" >&2; exit 2 ;;
esac
