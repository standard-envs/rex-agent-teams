#!/bin/bash
# The disposable CI container has only loopback and no seed, tokens or application data.
set -eu
umask 077
initdb -D /tmp/db --auth=trust --no-sync > /dev/null
pg_ctl -D /tmp/db -l /tmp/pg.log -o '-k /tmp -c wal_level=logical -h 127.0.0.1' -w start
export PGHOST=/tmp
createdb ge_test
createdb migrations
psql -X -v ON_ERROR_STOP=1 -d migrations -c 'CREATE EXTENSION vector'
