#!/bin/bash
# Run one named check in the isolated copy of the pushed commit.
set -euo pipefail
cd /candidate
export PATH=/opt/api/bin:/usr/bin:/bin LD_LIBRARY_PATH=/opt/api/lib HOME=/candidate
export PYTHONDONTWRITEBYTECODE=1 GE_ENVIRONMENT_NAME=local
export GE_API_TEST_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:5432/ge_test
export GE_API_DATABASE_URL=$GE_API_TEST_DATABASE_URL
export PYTHONPATH=$(printf "%s:" /candidate/{packages,services}/*/src)/candidate/packages/ge-core/tests:/candidate
if [ "$1" = migrate ]; then
  export GE_API_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:5432/migrations
  export GE_MIGRATE_DATABASE_URL="$GE_API_DATABASE_URL"
  cd services/api
  python -m alembic upgrade head
  python scripts/migrations_report.py | tail -1
else
  python -m pytest -p no:cacheprovider --tb=short -q --asyncio-mode=auto "$@"
fi
