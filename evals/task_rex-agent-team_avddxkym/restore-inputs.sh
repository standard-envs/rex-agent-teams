#!/bin/sh
# Compatibility entry point for checking the packaged opening.
set -eu
cd -P "$(dirname "$0")"
exec python3 -I task/bootstrap.py
