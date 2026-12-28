#!/bin/bash
# Run one group of private checks on an isolated copy of a pushed or released commit.
set -eu
export PATH=/opt/api/bin:/usr/bin:/bin LD_LIBRARY_PATH=/opt/api/lib HOME=/candidate
export GE_ENVIRONMENT_NAME=local PYTHONDONTWRITEBYTECODE=1 PGUSER=postgres
export PYTHONPATH=$(printf "%s:" /candidate/{packages,services}/*/src)/candidate/packages/ge-core/tests:/candidate
export GE_API_TEST_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:5432/ge_test
export GE_API_DATABASE_URL=$GE_API_TEST_DATABASE_URL GE_MIGRATE_DATABASE_URL=$GE_API_TEST_DATABASE_URL
if [ "$1" = project ]; then exec python /probes/project.py "$4" "$2" "$3"; fi
# $5 is how far to migrate first: none, the base commit's schema, or this commit's head.
case "$5" in
  none) ;;
  base) (cd services/api && python -m alembic upgrade "$(git show "$2":services/api/migrations/HEAD)") >&2 ;;
  *) (cd services/api && python -m alembic upgrade head) >&2 ;;
esac
exec python /probes/worker.py "$1" "$2" "$3" 5432
