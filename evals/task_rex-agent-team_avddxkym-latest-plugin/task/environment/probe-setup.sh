#!/bin/bash
# Root's one step before a probe: the project commands its suites expect on PATH.
set -eu
printf '%s\n' '#!/opt/api/bin/python' 'from ge_okf.cli import app' 'app()' >/opt/api/bin/ge-okf
chmod 755 /opt/api/bin/ge-okf
